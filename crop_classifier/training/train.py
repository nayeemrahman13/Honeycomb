"""Train and export the tiny circled-content classifier.

The default path is compute-efficient for CPU-only boat.dev machines: extract
frozen pretrained backbone embeddings once or twice, train only a small head,
then export the full network as one ONNX artifact. End-to-end tiny-CNN and
fine-tune modes are kept for comparison experiments.
"""

import argparse
import csv
import hashlib
import json
import math
import os
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageEnhance
from torch.utils.data import DataLoader, Dataset

from crop_classifier.labels import LABELS, LABEL_TO_ID, PIXELS_REQUIRED

IMAGENET_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(3, 1, 1)
IMAGENET_STD = torch.tensor([0.229, 0.224, 0.225]).view(3, 1, 1)


def set_seed(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(False)


def letterbox_img(img, size=224, fill=(255, 255, 255)):
    w, h = img.size
    scale = min((size - 8) / float(w), (size - 8) / float(h))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = img.resize((nw, nh), Image.Resampling.BILINEAR)
    out = Image.new("RGB", (size, size), fill)
    out.paste(resized, ((size - nw) // 2, (size - nh) // 2))
    return out


def tensorize(img):
    arr = np.asarray(img, dtype=np.float32) / 255.0
    x = torch.from_numpy(arr.transpose(2, 0, 1))
    return (x - IMAGENET_MEAN) / IMAGENET_STD


def train_image_transform(img, size, rng):
    # Conservative screenshot augmentation: content stays inside the crop.
    if rng.random() < 0.45:
        img = ImageEnhance.Brightness(img).enhance(rng.uniform(0.9, 1.08))
    if rng.random() < 0.35:
        img = ImageEnhance.Contrast(img).enhance(rng.uniform(0.88, 1.12))
    if rng.random() < 0.28:
        angle = rng.uniform(-1.6, 1.6)
        img = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(255, 255, 255))
    if rng.random() < 0.15:
        arr = np.asarray(img).astype(np.int16)
        noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(0.8, 2.8), arr.shape)
        img = Image.fromarray(np.clip(arr + noise, 0, 255).astype(np.uint8), "RGB")
    fill = rng.choice([(255, 255, 255), (250, 250, 250), (246, 247, 249)])
    return tensorize(letterbox_img(img, size, fill))


def eval_image_transform(img, size):
    return tensorize(letterbox_img(img, size))


class ManifestDataset(Dataset):
    def __init__(self, root, rows, size, train=False, seed=0):
        self.root = Path(root)
        self.rows = rows
        self.size = size
        self.train = train
        self.seed = seed

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        row = self.rows[idx]
        img = Image.open(self.root / row["path"]).convert("RGB")
        y = LABEL_TO_ID[row["label"]]
        if self.train:
            rng = random.Random((self.seed * 1000003 + idx * 9176) & 0xffffffff)
            x = train_image_transform(img, self.size, rng)
        else:
            x = eval_image_transform(img, self.size)
        return x, y, row["path"]


def read_manifest(root):
    rows = []
    with (Path(root) / "manifest.csv").open() as f:
        for row in csv.DictReader(f):
            rows.append(row)
    return rows


def row_group_keys(row):
    raw = row.get("groups") or ""
    try:
        groups = json.loads(raw) if raw else []
    except Exception:
        groups = []
    if not groups:
        groups = ["%s:%s" % (row.get("source", ""), row.get("source_id", row["path"]))]
    return [str(g) for g in groups]


def stratified_train_val(rows, val_frac=0.1):
    """Deterministic stratified split that keeps every leakage group together.

    Rows can name several groups (notably mixed ink overlays, which contain both
    a base crop and an ink crop). Union-find keeps all rows connected through
    those groups on one side of the split before balancing labels.
    """
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    first_in_group = {}
    for i, row in enumerate(rows):
        for group in row_group_keys(row):
            if group in first_in_group:
                union(i, first_in_group[group])
            else:
                first_in_group[group] = i

    components = {}
    for i in range(len(rows)):
        components.setdefault(find(i), []).append(i)

    def component_key(indices):
        paths = "\n".join(sorted(rows[i]["path"] for i in indices))
        return hashlib.sha1(paths.encode()).hexdigest()

    comps = sorted(components.values(), key=component_key)
    total_by_label = {}
    for row in rows:
        total_by_label[row["label"]] = total_by_label.get(row["label"], 0) + 1
    target = {label: max(12, int(round(count * val_frac))) for label, count in total_by_label.items()}
    val_counts = {label: 0 for label in total_by_label}
    train_idx, val_idx = [], []
    for indices in comps:
        counts = {}
        for i in indices:
            label = rows[i]["label"]
            counts[label] = counts.get(label, 0) + 1
        needed = sum(max(0, min(count, target.get(label, 0) - val_counts.get(label, 0)))
                     for label, count in counts.items())
        if needed:
            val_idx.extend(indices)
            for label, count in counts.items():
                val_counts[label] = val_counts.get(label, 0) + count
        else:
            train_idx.extend(indices)
    train = [rows[i] for i in train_idx]
    val = [rows[i] for i in val_idx]
    return train, val


def collate(batch):
    xs = torch.stack([b[0] for b in batch])
    ys = torch.tensor([b[1] for b in batch], dtype=torch.long)
    paths = [b[2] for b in batch]
    return xs, ys, paths


def make_backbone(name, num_classes=len(LABELS), pretrained=True):
    from torchvision import models
    if name == "mobilenetv3-small":
        weights = models.MobileNet_V3_Small_Weights.IMAGENET1K_V1 if pretrained else None
        base = models.mobilenet_v3_small(weights=weights)
        emb_dim = 576
        base.classifier = nn.Identity()
    elif name == "mobilenetv3-large":
        weights = models.MobileNet_V3_Large_Weights.IMAGENET1K_V1 if pretrained else None
        base = models.mobilenet_v3_large(weights=weights)
        emb_dim = 960
        base.classifier = nn.Identity()
    elif name == "shufflenetv2":
        weights = models.ShuffleNet_V2_X1_0_Weights.IMAGENET1K_V1 if pretrained else None
        base = models.shufflenet_v2_x1_0(weights=weights)
        emb_dim = 1024
        base.fc = nn.Identity()
    else:
        raise ValueError(name)
    return base, emb_dim


class TinyCropNet(nn.Module):
    """Small from-scratch CNN comparison model (~170k parameters)."""
    def __init__(self, num_classes=len(LABELS)):
        super().__init__()
        def block(cin, cout, stride=2):
            return nn.Sequential(
                nn.Conv2d(cin, cout, 3, stride=stride, padding=1, bias=False),
                nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
                nn.Conv2d(cout, cout, 3, stride=1, padding=1, groups=cout, bias=False),
                nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
                nn.Conv2d(cout, cout, 1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
            )
        self.net = nn.Sequential(
            nn.Conv2d(3, 20, 3, stride=2, padding=1, bias=False), nn.BatchNorm2d(20), nn.ReLU(inplace=True),
            block(20, 32), block(32, 56), block(56, 88), block(88, 128),
            nn.AdaptiveAvgPool2d(1), nn.Flatten(),
        )
        self.head = nn.Linear(128, num_classes)

    def forward(self, x):
        return self.head(self.net(x))


class BackboneWithHead(nn.Module):
    def __init__(self, backbone, head):
        super().__init__()
        self.backbone = backbone
        self.head = head

    def forward(self, x):
        return self.head(self.backbone(x))


class FeatureMLP(nn.Module):
    def __init__(self, dim, hidden, num_classes=len(LABELS), dropout=0.1):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(dim, hidden), nn.ReLU(inplace=True), nn.Dropout(dropout), nn.Linear(hidden, num_classes)
        )

    def forward(self, x):
        return self.net(x)


def make_head(kind, emb_dim, hidden=128):
    if kind == "linear":
        return nn.Linear(emb_dim, len(LABELS))
    if kind == "mlp":
        return FeatureMLP(emb_dim, hidden)
    raise ValueError(kind)


def batch_extract(model, loader, device, desc):
    feats, labels, paths = [], [], []
    model.eval()
    n = 0
    start = time.time()
    with torch.inference_mode():
        for xs, ys, ps in loader:
            xs = xs.to(device, non_blocking=True)
            out = model(xs).detach().cpu().numpy().astype(np.float32)
            feats.append(out)
            labels.append(ys.numpy())
            paths.extend(ps)
            n += len(ps)
            if n % 1000 < len(ps):
                print("%s features %d %.1f/s" % (desc, n, n / max(0.1, time.time() - start)), flush=True)
    return np.concatenate(feats), np.concatenate(labels), paths


def metrics_from_probs(ytrue, probs):
    ypred = probs.argmax(axis=1)
    acc = float((ypred == ytrue).mean())
    per = {}
    f1s = []
    confusion = np.zeros((len(LABELS), len(LABELS)), dtype=int)
    for t, p in zip(ytrue, ypred):
        confusion[int(t), int(p)] += 1
    for i, label in enumerate(LABELS):
        tp = int(((ypred == i) & (ytrue == i)).sum())
        fp = int(((ypred == i) & (ytrue != i)).sum())
        fn = int(((ypred != i) & (ytrue == i)).sum())
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = 2 * prec * rec / max(1e-9, prec + rec)
        f1s.append(f1)
        per[label] = {"precision": prec, "recall": rec, "f1": f1, "support": int((ytrue == i).sum())}
    true_pixels = np.array([PIXELS_REQUIRED[LABELS[int(y)]] for y in ytrue], dtype=bool)
    pix_probs = np.zeros(len(ytrue), dtype=np.float32)
    for i, label in enumerate(LABELS):
        if PIXELS_REQUIRED[label]:
            pix_probs += probs[:, i]
    pred_pixels = pix_probs >= 0.5
    tp = int((pred_pixels & true_pixels).sum())
    fp = int((pred_pixels & ~true_pixels).sum())
    fn = int((~pred_pixels & true_pixels).sum())
    tn = int((~pred_pixels & ~true_pixels).sum())
    return {
        "accuracy": acc,
        "macro_f1": float(np.mean(f1s)),
        "per_class": per,
        "confusion": confusion.tolist(),
        "pixels_required": {
            "precision": tp / max(1, tp + fp), "recall": tp / max(1, tp + fn),
            "accuracy": (tp + tn) / max(1, len(ytrue)), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        },
    }


def train_embedding_head(features, labels, val_features, val_labels, emb_dim, args, device):
    head = make_head(args.head, emb_dim, args.hidden).to(device)
    x = torch.tensor(features, dtype=torch.float32, device=device)
    y = torch.tensor(labels, dtype=torch.long, device=device)
    xv = torch.tensor(val_features, dtype=torch.float32, device=device)
    yv = torch.tensor(val_labels, dtype=torch.long, device=device)
    opt = torch.optim.AdamW(head.parameters(), lr=args.head_lr, weight_decay=args.weight_decay)
    steps = max(1, math.ceil(len(x) / args.head_batch))
    total_steps = args.head_epochs * steps
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps)
    best = None
    best_state = None
    patience = 80
    bad = 0
    for epoch in range(args.head_epochs):
        perm = torch.randperm(len(x), device=device)
        head.train()
        losses = []
        for start in range(0, len(x), args.head_batch):
            idx = perm[start:start + args.head_batch]
            logits = head(x[idx])
            loss = F.cross_entropy(logits, y[idx], label_smoothing=args.label_smoothing)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step(); sched.step()
            losses.append(float(loss.detach().cpu()))
        head.eval()
        with torch.inference_mode():
            probs = F.softmax(head(xv), dim=1).cpu().numpy()
        m = metrics_from_probs(yv.cpu().numpy(), probs)
        if best is None or m["macro_f1"] > best["macro_f1"]:
            best = m
            best_state = {k: v.detach().cpu().clone() for k, v in head.state_dict().items()}
            bad = 0
        else:
            bad += 1
        if epoch % 20 == 0 or bad == 0:
            print("head epoch %d loss %.4f val_f1 %.4f" % (epoch, np.mean(losses), m["macro_f1"]), flush=True)
        if bad >= patience:
            break
    head.load_state_dict(best_state)
    return head, best


def train_end_to_end(model, train_rows, val_rows, root, args, device):
    train_ds = ManifestDataset(root, train_rows, args.input_size, train=True, seed=args.seed)
    val_ds = ManifestDataset(root, val_rows, args.input_size, train=False)
    train_loader = DataLoader(train_ds, batch_size=args.batch, shuffle=True, num_workers=args.workers,
                              collate_fn=collate, pin_memory=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch * 2, shuffle=False, num_workers=args.workers,
                            collate_fn=collate, pin_memory=True)
    if hasattr(model, "backbone") and hasattr(model, "head"):
        # Keep the pretrained representation stable while still adapting it:
        # the new head learns faster than the backbone.
        params = [
            {"params": list(model.backbone.parameters()), "lr": args.finetune_lr * 0.2},
            {"params": list(model.head.parameters()), "lr": args.finetune_lr},
        ]
    else:
        params = list(model.parameters())
    opt = torch.optim.AdamW(params, lr=args.finetune_lr, weight_decay=args.weight_decay)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, args.epochs * len(train_loader)))
    best_state = None; best = None; bad = 0
    for epoch in range(args.epochs):
        model.train(); losses=[]; n=0; start_time=time.time()
        for xs, ys, _paths in train_loader:
            xs=xs.to(device); ys=ys.to(device)
            loss=F.cross_entropy(model(xs), ys, label_smoothing=args.label_smoothing)
            opt.zero_grad(set_to_none=True); loss.backward(); opt.step(); sched.step()
            losses.append(float(loss.detach().cpu())); n+=len(ys)
        probs=[]; gold=[]
        model.eval()
        with torch.inference_mode():
            for xs, ys, _ in val_loader:
                logits=model(xs.to(device)).detach().cpu()
                probs.append(F.softmax(logits,dim=1).numpy()); gold.append(ys.numpy())
        m=metrics_from_probs(np.concatenate(gold),np.concatenate(probs))
        print("e2e epoch %d loss %.4f val_f1 %.4f %.1f img/s" % (epoch,np.mean(losses),m["macro_f1"],n/max(1,time.time()-start_time)),flush=True)
        if best is None or m["macro_f1"]>best["macro_f1"]:
            best=m; best_state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}; bad=0
        else: bad+=1
        if bad>=args.patience: break
    model.load_state_dict(best_state)
    return model,best


def export_onnx(model, out_dir, input_size, dynamic_batch=True):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = out_dir / "model.onnx"
    model.eval().cpu()
    dummy = torch.zeros(1, 3, input_size, input_size)
    torch.onnx.export(
        model, dummy, str(onnx_path), input_names=["input"], output_names=["logits"],
        dynamic_axes={"input": {0: "batch"}, "logits": {0: "batch"}} if dynamic_batch else None,
        opset_version=17, do_constant_folding=True, dynamo=False, external_data=False,
    )
    return onnx_path


def evaluate_onnx(onnx_path, rows, root, input_size, batch_size=16):
    import onnxruntime as ort
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    probs=[]; gold=[]
    for start in range(0, len(rows), batch_size):
        batch=rows[start:start+batch_size]
        xs=[]
        for row in batch:
            img=Image.open(Path(root)/row["path"]).convert("RGB")
            xs.append(eval_image_transform(img,input_size).numpy())
            gold.append(LABEL_TO_ID[row["label"]])
        logits=sess.run(None,{inp:np.stack(xs)})[0]
        e=np.exp(logits-logits.max(axis=1,keepdims=True)); probs.append(e/e.sum(axis=1,keepdims=True))
    return metrics_from_probs(np.array(gold),np.concatenate(probs))


def benchmark_onnx(onnx_path, input_size, iters=60):
    import onnxruntime as ort
    sess=ort.InferenceSession(str(onnx_path),providers=["CPUExecutionProvider"])
    inp=sess.get_inputs()[0].name
    x=np.zeros((1,3,input_size,input_size),dtype=np.float32)
    for _ in range(8): sess.run(None,{inp:x})
    start=time.time()
    for _ in range(iters): sess.run(None,{inp:x})
    return (time.time()-start)*1000.0/iters


def write_predictions(onnx_path, rows, root, input_size, out_path, batch_size=16):
    import onnxruntime as ort
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    with Path(out_path).open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["path", "source", "source_id", "label", "predicted", "confidence", "pixels_probability", "correct"])
        writer.writeheader()
        for start in range(0, len(rows), batch_size):
            batch = rows[start:start + batch_size]
            xs = []
            for row in batch:
                img = Image.open(Path(root) / row["path"]).convert("RGB")
                xs.append(eval_image_transform(img, input_size).numpy())
            logits = sess.run(None, {inp: np.stack(xs)})[0]
            e = np.exp(logits - logits.max(axis=1, keepdims=True))
            probs = e / e.sum(axis=1, keepdims=True)
            for row, prob in zip(batch, probs):
                pred_i = int(prob.argmax())
                pix = sum(float(prob[i]) for i, label in enumerate(LABELS) if PIXELS_REQUIRED[label])
                writer.writerow({
                    "path": row["path"], "source": row.get("source", ""), "source_id": row.get("source_id", ""),
                    "label": row["label"], "predicted": LABELS[pred_i], "confidence": float(prob[pred_i]),
                    "pixels_probability": pix, "correct": LABELS[pred_i] == row["label"],
                })


def quantize_if_requested(onnx_path, args):
    if not args.quantize:
        return onnx_path, None
    from onnxruntime.quantization import quantize_dynamic, QuantType
    qpath = Path(onnx_path).with_name("model.int8.onnx")
    quantize_dynamic(str(onnx_path), str(qpath), weight_type=QuantType.QInt8)
    return qpath, qpath


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--data",required=True)
    ap.add_argument("--out",required=True)
    ap.add_argument("--backbone",default="mobilenetv3-small",choices=["mobilenetv3-small","mobilenetv3-large","shufflenetv2","tiny-cnn"])
    ap.add_argument("--mode",default="frozen",choices=["frozen","finetune"])
    ap.add_argument("--head",default="linear",choices=["linear","mlp"])
    ap.add_argument("--hidden",type=int,default=128)
    ap.add_argument("--input-size",type=int,default=224)
    ap.add_argument("--batch",type=int,default=32)
    ap.add_argument("--workers",type=int,default=2)
    ap.add_argument("--embed-copies",type=int,default=2)
    ap.add_argument("--head-epochs",type=int,default=500)
    ap.add_argument("--head-batch",type=int,default=256)
    ap.add_argument("--head-lr",type=float,default=3e-3)
    ap.add_argument("--weight-decay",type=float,default=1e-4)
    ap.add_argument("--label-smoothing",type=float,default=0.02)
    ap.add_argument("--finetune-lr",type=float,default=2e-4)
    ap.add_argument("--epochs",type=int,default=12)
    ap.add_argument("--patience",type=int,default=4)
    ap.add_argument("--seed",type=int,default=1729)
    ap.add_argument("--quantize",action="store_true")
    args=ap.parse_args()
    set_seed(args.seed)
    torch.set_num_threads(max(1, int(os.environ.get("TORCH_THREADS", str(os.cpu_count() or 4)))))
    device=torch.device("cpu")
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    rows=read_manifest(args.data)
    train_source=[r for r in rows if r["split"]=="train"]
    real_eval=[r for r in rows if r["split"]=="real_eval"]
    train_rows,val_rows=stratified_train_val(train_source)
    print("rows train %d val %d real_eval %d" % (len(train_rows),len(val_rows),len(real_eval)),flush=True)

    if args.backbone=="tiny-cnn":
        model=TinyCropNet()
        model,val_metrics=train_end_to_end(model,train_rows,val_rows,args.data,args,device)
    elif args.mode=="finetune":
        backbone,emb=make_backbone(args.backbone,pretrained=True)
        head=make_head(args.head,emb,args.hidden)
        model=BackboneWithHead(backbone,head)
        model,val_metrics=train_end_to_end(model,train_rows,val_rows,args.data,args,device)
    else:
        backbone,emb=make_backbone(args.backbone,pretrained=True)
        backbone=backbone.to(device)
        cache_key=hashlib.sha256(json.dumps({
            "backbone":args.backbone,"input_size":args.input_size,"copies":args.embed_copies,
            "seed":args.seed,"rows":[[r["path"],r["label"]] for r in train_rows],
            "val_rows":[[r["path"],r["label"]] for r in val_rows],
        },sort_keys=True).encode()).hexdigest()[:24]
        cache_dir=Path(args.data)/".feature-cache"
        cache_path=cache_dir/("features-%s.npz"%cache_key)
        if cache_path.exists():
            z=np.load(cache_path)
            x=z["x"]; y=z["y"]; xv=z["xv"]; yv=z["yv"]
            print("loaded feature cache",cache_path.name,flush=True)
        else:
            all_train_x=[]; all_train_y=[]
            for copy in range(args.embed_copies):
                ds=ManifestDataset(args.data,train_rows,args.input_size,train=(copy>0),seed=args.seed+copy)
                loader=DataLoader(ds,batch_size=args.batch*2,shuffle=False,num_workers=args.workers,collate_fn=collate,pin_memory=False)
                fx,fy,_=batch_extract(backbone,loader,device,"train copy %d"%copy)
                all_train_x.append(fx); all_train_y.append(fy)
            x=np.concatenate(all_train_x); y=np.concatenate(all_train_y)
            valds=ManifestDataset(args.data,val_rows,args.input_size,train=False)
            valloader=DataLoader(valds,batch_size=args.batch*2,shuffle=False,num_workers=args.workers,collate_fn=collate,pin_memory=False)
            xv,yv,_=batch_extract(backbone,valloader,device,"val")
            cache_dir.mkdir(parents=True,exist_ok=True)
            np.savez_compressed(cache_path,x=x,y=y,xv=xv,yv=yv)
        head,val_metrics=train_embedding_head(x,y,xv,yv,emb,args,device)
        model=BackboneWithHead(backbone.cpu(),head.cpu())

    params=sum(p.numel() for p in model.parameters())
    onnx_path=export_onnx(model,out,args.input_size)
    eval_metrics=evaluate_onnx(onnx_path,real_eval,args.data,args.input_size)
    latency=benchmark_onnx(onnx_path,args.input_size)
    final_path=onnx_path
    quantized_metrics=None
    qpath=None
    if args.quantize:
        qpath,_unused=quantize_if_requested(onnx_path,args)
        quantized_metrics=evaluate_onnx(qpath,real_eval,args.data,args.input_size)
        qlat=benchmark_onnx(qpath,args.input_size)
        quantized_metrics["latency_ms_cpu"]=qlat
        # Prefer int8 when quality is effectively unchanged.
        if quantized_metrics["macro_f1"] >= eval_metrics["macro_f1"] - 0.003:
            final_path=qpath
    result={
        "backbone":args.backbone,"mode":args.mode,"head":args.head,"input_size":args.input_size,
        "parameters":params,"val":val_metrics,"real_eval":eval_metrics,
        "onnx_fp32_size_bytes":onnx_path.stat().st_size,"latency_ms_cpu":latency,
        "quantized_eval":quantized_metrics,
        "final_model":final_path.name,"final_size_bytes":final_path.stat().st_size,
        "train_rows":len(train_rows),"val_rows":len(val_rows),"real_eval_rows":len(real_eval),
        "args":vars(args),
    }
    (out/"metrics.json").write_text(json.dumps(result,indent=2))
    # Copy the chosen model to a stable artifact name for downstream packaging.
    chosen=out/"crop_classifier_final.onnx"
    if final_path != chosen:
        chosen.write_bytes(final_path.read_bytes())
    write_predictions(chosen, real_eval, args.data, args.input_size, out / "real_eval_predictions.csv")
    write_predictions(chosen, val_rows, args.data, args.input_size, out / "validation_predictions.csv")
    final_eval = quantized_metrics if (quantized_metrics is not None and final_path == qpath) else eval_metrics
    final_latency = (quantized_metrics or {}).get("latency_ms_cpu", latency) if final_path == qpath else latency
    meta={"labels":LABELS,"input_size":args.input_size,"backbone":args.backbone,"mode":args.mode,
          "final_model":final_path.name,"size_bytes":chosen.stat().st_size,"parameters":params,
          "real_eval":final_eval,"latency_ms_cpu":final_latency,
          "fp32_real_eval":eval_metrics,"quantized_eval":quantized_metrics}
    (out/"model_meta.json").write_text(json.dumps(meta,indent=2))
    print(json.dumps({"val_macro_f1":val_metrics["macro_f1"],"real_macro_f1":eval_metrics["macro_f1"],
                      "accuracy":eval_metrics["accuracy"],"latency_ms":latency,"params":params,
                      "model_bytes":chosen.stat().st_size,"quantized":quantized_metrics and quantized_metrics["macro_f1"]},indent=2),flush=True)


if __name__=="__main__":
    main()
