"""Build the public/synthetic circled-content dataset.

Public rows are read directly from pinned Hugging Face parquet files. This is
slower to download than a metadata API but deterministic and avoids rate
limits. No Honeycomb user highlights, chats, screenshots, or history are used.
"""

import argparse
import csv
import hashlib
import io
import json
import random
import time
import urllib.request
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from PIL import Image

from crop_classifier.labels import LABELS

USER_AGENT = "honeycomb-crop-classifier-research/1.0"
HF = "https://huggingface.co/datasets"
REVISIONS = {
    "HuggingFaceM4/ChartQA": "b605b6e08b57faf4359aeb2fe6a3ca595f99b6c5",
    "linxy/LaTeX_OCR": "e4167ee052306f9fa006ea6703161956f8af9f6e",
    "Xenova/quickdraw-small": "8ecd85f5447fbac0f20e10ce7dc59b149c832d8d",
    "lmms-lab-encoder/ai2d": "c83a9b9692933aff8349157c88a413df9d02c4e5",
    "docling-project/DocLayNet-v1.1": "5e89392376049f4d589ea339ed64468310ed5c3f",
}


def hf_file(dataset, path):
    return HF + "/" + dataset + "/resolve/" + REVISIONS[dataset] + "/" + path


URLS = {
    "chart_train": [hf_file("HuggingFaceM4/ChartQA", "data/train-00000-of-00003-49492f364babfa44.parquet")],
    "chart_eval": [hf_file("HuggingFaceM4/ChartQA", "data/val-00000-of-00001-0f11003c77497969.parquet")],
    "latex_train": [hf_file("linxy/LaTeX_OCR", "full/train-00000-of-00001.parquet")],
    "latex_eval": [hf_file("linxy/LaTeX_OCR", "full/validation-00000-of-00001.parquet")],
    "quickdraw_train": [hf_file("Xenova/quickdraw-small", "data/train-00000-of-00004-50b6356649b58554.parquet")],
    "quickdraw_eval": [hf_file("Xenova/quickdraw-small", "data/valid-00000-of-00001-e839906e4a48ea50.parquet")],
    "ai2d": [
        hf_file("lmms-lab-encoder/ai2d", "data/test-00000-of-00002.parquet"),
        hf_file("lmms-lab-encoder/ai2d", "data/test-00001-of-00002.parquet"),
    ],
    "doclaynet_train": [hf_file("docling-project/DocLayNet-v1.1", "data/train-00000-of-00029-8b4e0831de777e83.parquet")],
    "doclaynet_eval": [hf_file("docling-project/DocLayNet-v1.1", "data/test-00000-of-00002-635b47e9044a436c.parquet")],
}

CAT_FORMULA = 3
CAT_LIST = 4
CAT_PICTURE = 7
CAT_SECTION = 8
CAT_TABLE = 9
CAT_TEXT = 10


def sha_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def download(url, dest):
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 1024:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print("download", url.split("/")[-1], flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    start = time.time()
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        while True:
            chunk = resp.read(8 * 1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)
    print("downloaded %.1f MB in %.1fs" % (dest.stat().st_size / 1e6, time.time() - start), flush=True)
    return dest


def iter_parquet_rows(key, cache_dir, max_rows=None, batch_size=32):
    yielded = 0
    for url in URLS[key]:
        path = download(url, Path(cache_dir) / key / url.split("/")[-1])
        pf = pq.ParquetFile(str(path))
        for batch in pf.iter_batches(batch_size=batch_size):
            for row in batch.to_pylist():
                yield yielded, row
                yielded += 1
                if max_rows is not None and yielded >= max_rows:
                    return


def image_from_row(row):
    image = row.get("image")
    if not isinstance(image, dict):
        return None, None
    raw = image.get("bytes")
    if not raw:
        return None, None
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.load()
        return raw, img
    except Exception:
        return None, None


def limit_image(img, max_side=1100):
    w, h = img.size
    scale = min(1.0, float(max_side) / max(w, h))
    if scale >= 1.0:
        return img
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.BILINEAR)


def pad_image(img, rng, min_pad=8, max_frac=0.16, color=None):
    w, h = img.size
    px = int(min_pad + rng.random() * w * max_frac * 0.25)
    py = int(min_pad + rng.random() * h * max_frac * 0.25)
    base = color or rng.choice([(255, 255, 255), (250, 250, 248), (246, 247, 249), (252, 252, 252)])
    out = Image.new("RGB", (w + 2 * px, h + 2 * py), base)
    out.paste(img, (px, py))
    return out


def recolor_ink(img, rng):
    # quickdraw-small stores tiny white-on-black raster sketches. Normalize to
    # dark strokes on light paper before recoloring them as pen marks.
    arr = np.asarray(img.convert("L"), dtype=np.uint8)
    if float(np.median(arr)) < 128.0:
        arr = 255 - arr
    alpha = 255 - arr
    alpha = np.clip((alpha.astype(np.int16) - 18) * 1.35, 0, 255).astype(np.uint8)
    color = rng.choice([(35, 55, 155), (180, 30, 45), (20, 110, 70), (30, 30, 30), (120, 55, 160)])
    bg = rng.choice([(255, 255, 255), (252, 252, 248), (248, 249, 251)])
    out = np.zeros((arr.shape[0], arr.shape[1], 3), dtype=np.uint8)
    out[:, :] = bg
    a = (alpha.astype(np.float32) / 255.0)[:, :, None]
    fg = np.array(color, dtype=np.float32)[None, None, :]
    out = (out.astype(np.float32) * (1 - a) + fg * a).astype(np.uint8)
    result = Image.fromarray(out, "RGB")
    if max(result.size) < 96:
        scale = rng.uniform(4.0, 7.0)
        result = result.resize((max(1, int(result.size[0] * scale)), max(1, int(result.size[1] * scale))), Image.Resampling.BILINEAR)
    return pad_image(result, rng, min_pad=10, max_frac=0.2)


class ImageStore:
    def __init__(self, root):
        self.root = Path(root)
        self.image_dir = self.root / "images"
        self.image_dir.mkdir(parents=True, exist_ok=True)
        self.rows = []
        self.seen = set()

    def save(self, img, split, label, source, source_id, content_key=None, domain="public", groups=None):
        if label not in LABELS:
            raise ValueError("bad label " + label)
        img = limit_image(img.convert("RGB"))
        if content_key is None:
            small = img.resize((64, 64))
            content_key = hashlib.sha256(small.tobytes()).hexdigest()
        key = (split, label, content_key)
        if key in self.seen:
            return False
        self.seen.add(key)
        digest = hashlib.sha1((source + "|" + str(source_id) + "|" + label + "|" + content_key).encode()).hexdigest()[:20]
        name = "%s_%s.jpg" % (label, digest)
        path = self.image_dir / name
        img.save(path, "JPEG", quality=93, optimize=True)
        group_list = groups or ["%s:%s" % (source, source_id)]
        self.rows.append({
            "split": split, "label": label, "path": "images/" + name,
            "source": source, "source_id": str(source_id), "domain": domain,
            "groups": json.dumps(group_list, separators=(",", ":")),
        })
        return True

    def write_manifest(self):
        out = self.root / "manifest.csv"
        with out.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["split", "label", "path", "source", "source_id", "domain", "groups"])
            writer.writeheader()
            writer.writerows(self.rows)
        counts = {}
        for row in self.rows:
            counts[(row["split"], row["label"])] = counts.get((row["split"], row["label"]), 0) + 1
        summary = {"counts": {"|".join(k): v for k, v in sorted(counts.items())}, "rows": len(self.rows)}
        (self.root / "dataset_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True))
        return summary


def collect_full_images(store, key, label, out_split, target, rng, transform=None, max_rows=None, source=None):
    saved = 0
    seen_raw = set()
    max_rows = max_rows or target * 5
    for row_idx, row in iter_parquet_rows(key, store.root / "parquet", max_rows=max_rows):
        raw, img = image_from_row(row)
        if img is None:
            continue
        raw_key = sha_bytes(raw)
        if raw_key in seen_raw:
            continue
        seen_raw.add(raw_key)
        try:
            if transform:
                img = transform(img, rng)
            elif label in ("equation", "ink"):
                img = pad_image(img, rng)
            if store.save(img, out_split, label, source or key, row_idx, content_key=raw_key):
                saved += 1
                if saved >= target:
                    break
        except Exception:
            continue
    print("collected", key, label, out_split, saved, flush=True)
    return saved


def crop_box(img, box, rng, margin_frac=0.06):
    w, h = img.size
    x, y, bw, bh = [float(v) for v in box]
    mx = bw * margin_frac * (0.5 + rng.random())
    my = bh * margin_frac * (0.5 + rng.random())
    left = max(0, int(x - mx)); top = max(0, int(y - my))
    right = min(w, int(x + bw + mx + 1)); bottom = min(h, int(y + bh + my + 1))
    if right - left < 20 or bottom - top < 12:
        return None
    return img.crop((left, top, right, bottom))


def plausible_region(box, img_size, min_w=55, min_h=20, max_area_frac=0.88):
    x, y, w, h = [float(v) for v in box]
    W, H = img_size
    return w >= min_w and h >= min_h and w * h <= W * H * max_area_frac and x > -20 and y > -20


def collect_doclaynet(store, key, out_split, targets, rng, max_pages):
    counts = {"table": 0, "text": 0, "equation": 0, "mixed": 0}
    wanted = {k: int(v) for k, v in targets.items() if v}
    for row_idx, row in iter_parquet_rows(key, store.root / "parquet", max_rows=max_pages, batch_size=4):
        raw, img = image_from_row(row)
        if img is None:
            continue
        boxes = row.get("bboxes") or []
        cats = row.get("category_id") or []
        if not isinstance(boxes, list) or not isinstance(cats, list):
            continue
        per_page = {"table": 0, "text": 0, "equation": 0}
        candidates = []
        for bi, (box, cat) in enumerate(zip(boxes, cats)):
            if cat not in (CAT_TABLE, CAT_TEXT, CAT_FORMULA) or not plausible_region(box, img.size):
                continue
            label = {CAT_TABLE: "table", CAT_TEXT: "text", CAT_FORMULA: "equation"}[cat]
            candidates.append((bi, box, cat, label))
        rng.shuffle(candidates)
        for bi, box, cat, label in candidates:
            if counts.get(label, 0) >= wanted.get(label, 0) or per_page[label] >= 2:
                continue
            crop = crop_box(img, box, rng)
            if crop is None:
                continue
            sid = "%s-b%s" % (row_idx, bi)
            if store.save(crop, out_split, label, key, sid, domain="public", groups=["%s/page/%s" % (key, row_idx)]):
                counts[label] += 1
                per_page[label] += 1
        if counts.get("mixed", 0) < wanted.get("mixed", 0):
            significant = []
            for bi, (box, cat) in enumerate(zip(boxes, cats)):
                if cat in (CAT_FORMULA, CAT_LIST, CAT_PICTURE, CAT_SECTION, CAT_TABLE, CAT_TEXT) and plausible_region(box, img.size, min_w=35, min_h=14):
                    significant.append((bi, box, cat))
            mixed_candidates = []
            for i in range(len(significant)):
                for j in range(i + 1, min(len(significant), i + 8)):
                    b1i, b1, c1 = significant[i]
                    b2i, b2, c2 = significant[j]
                    nontext1 = c1 in (CAT_FORMULA, CAT_PICTURE, CAT_TABLE)
                    nontext2 = c2 in (CAT_FORMULA, CAT_PICTURE, CAT_TABLE)
                    if not ((nontext1 and c2 in (CAT_TEXT, CAT_LIST, CAT_SECTION)) or
                            (nontext2 and c1 in (CAT_TEXT, CAT_LIST, CAT_SECTION)) or
                            (nontext1 and nontext2 and c1 != c2)):
                        continue
                    x1 = min(b1[0], b2[0]); y1 = min(b1[1], b2[1])
                    x2 = max(b1[0] + b1[2], b2[0] + b2[2]); y2 = max(b1[1] + b1[3], b2[1] + b2[3])
                    uw, uh = x2 - x1, y2 - y1
                    if uw < 100 or uh < 55 or uw * uh > img.size[0] * img.size[1] * 0.82:
                        continue
                    gapx = max(0, max(b1[0], b2[0]) - min(b1[0] + b1[2], b2[0] + b2[2]))
                    gapy = max(0, max(b1[1], b2[1]) - min(b1[1] + b1[3], b2[1] + b2[3]))
                    if gapx < 130 and gapy < 130:
                        mixed_candidates.append((b1i, b2i, [x1, y1, uw, uh]))
            if mixed_candidates:
                b1i, b2i, union = rng.choice(mixed_candidates)
                crop = crop_box(img, union, rng, margin_frac=0.035)
                if crop is not None:
                    sid = "%s-m%s-%s" % (row_idx, b1i, b2i)
                    if store.save(crop, out_split, "mixed", key, sid, domain="public", groups=["%s/page/%s" % (key, row_idx)]):
                        counts["mixed"] += 1
        if row_idx % 25 == 0:
            print(key, row_idx, counts, flush=True)
        if all(counts.get(k, 0) >= v for k, v in wanted.items()):
            break
    print("doclaynet", key, counts, flush=True)
    return counts


def collect_ai2d(store, train_target, eval_target, rng, max_rows=5000):
    train_saved = eval_saved = 0
    seen_raw = set()
    for row_idx, row in iter_parquet_rows("ai2d", store.root / "parquet", max_rows=max_rows):
        raw, img = image_from_row(row)
        if img is None:
            continue
        key = sha_bytes(raw)
        if key in seen_raw:
            continue
        seen_raw.add(key)
        bucket = int(key[:8], 16) % 10
        split = "real_eval" if bucket == 0 else "train"
        if split == "real_eval" and eval_saved >= eval_target:
            split = "train"
        if split == "train" and train_saved >= train_target:
            continue
        img = pad_image(img, rng, min_pad=4, max_frac=0.08)
        if store.save(img, split, "diagram", "ai2d-public", row_idx, content_key=key):
            if split == "real_eval":
                eval_saved += 1
            else:
                train_saved += 1
        if train_saved >= train_target and eval_saved >= eval_target:
            break
    print("ai2d", {"train": train_saved, "real_eval": eval_saved}, flush=True)
    return {"train": train_saved, "real_eval": eval_saved}


def overlay_ink(base, ink, rng):
    base = base.convert("RGB").copy()
    ink = recolor_ink(ink, rng).convert("RGB")
    bw, bh = base.size
    scale = min(bw / ink.size[0], bh / ink.size[1]) * rng.uniform(0.55, 0.9)
    ink = ink.resize((max(1, int(ink.size[0] * scale)), max(1, int(ink.size[1] * scale))), Image.Resampling.BILINEAR)
    x = rng.randint(0, max(0, bw - ink.size[0]))
    y = rng.randint(0, max(0, bh - ink.size[1]))
    arr = np.asarray(base).astype(np.float32)
    ii = np.asarray(ink).astype(np.float32)
    mask = (255 - ii.mean(axis=2)) / 255.0
    alpha = (mask * rng.uniform(0.65, 0.9))[:, :, None]
    region = arr[y:y + ink.size[1], x:x + ink.size[0]]
    region[:] = region * (1 - alpha) + ii * alpha
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def build(args):
    rng = random.Random(args.seed)
    store = ImageStore(args.out)
    target = args.real_train_per_class
    print("collecting public benchmark crops", flush=True)

    collect_full_images(store, "chart_train", "chart", "train", target, rng)
    collect_full_images(store, "chart_eval", "chart", "real_eval", args.real_eval_per_class, rng)
    collect_full_images(store, "latex_train", "equation", "train", target, rng)
    collect_full_images(store, "latex_eval", "equation", "real_eval", args.real_eval_per_class, rng)
    collect_full_images(store, "quickdraw_train", "ink", "train", target, rng, transform=recolor_ink)
    collect_full_images(store, "quickdraw_eval", "ink", "real_eval", args.real_eval_per_class, rng, transform=recolor_ink)
    collect_ai2d(store, target, args.real_eval_per_class, rng)

    doc_targets = {"table": target, "text": target, "equation": 120, "mixed": target}
    collect_doclaynet(store, "doclaynet_train", "train", doc_targets, rng, args.doclaynet_train_pages)
    eval_targets = {"table": args.real_eval_per_class, "text": args.real_eval_per_class,
                    "equation": 10, "mixed": args.real_eval_per_class}
    collect_doclaynet(store, "doclaynet_eval", "real_eval", eval_targets, rng, args.doclaynet_eval_pages)

    from crop_classifier.training import synthetic
    if args.synthetic_train_per_class:
        synthetic.add_synthetic(store, "train", args.synthetic_train_per_class, rng)

    rows_before = list(store.rows)
    by_label = {}
    for row in rows_before:
        if row["split"] == "train" and row["label"] in ("table", "chart", "equation", "diagram", "text"):
            by_label.setdefault(row["label"], []).append(row)
    ink_rows = [r for r in rows_before if r["split"] == "train" and r["label"] == "ink"]
    made = 0
    if ink_rows and by_label:
        bases = [r for rows in by_label.values() for r in rows]
        for _i in range(args.mixed_overlay_count):
            base_row = rng.choice(bases)
            ink_row = rng.choice(ink_rows)
            try:
                base = Image.open(store.root / base_row["path"]).convert("RGB")
                ink = Image.open(store.root / ink_row["path"]).convert("RGB")
                mixed = overlay_ink(base, ink, rng)
                sid = "overlay-%s-%s" % (base_row["source_id"], ink_row["source_id"])
                overlay_groups = []
                for parent in (base_row, ink_row):
                    try:
                        overlay_groups.extend(json.loads(parent.get("groups") or "[]"))
                    except Exception:
                        pass
                if store.save(mixed, "train", "mixed", "public-overlay", sid, domain="public-derived", groups=overlay_groups or None):
                    made += 1
            except Exception:
                pass
    print("mixed overlays", made, flush=True)
    summary = store.write_manifest()
    print(json.dumps(summary, indent=2, sort_keys=True), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1729)
    ap.add_argument("--real-train-per-class", type=int, default=1100)
    ap.add_argument("--real-eval-per-class", type=int, default=70)
    ap.add_argument("--synthetic-train-per-class", type=int, default=900)
    ap.add_argument("--mixed-overlay-count", type=int, default=900)
    ap.add_argument("--doclaynet-train-pages", type=int, default=500)
    ap.add_argument("--doclaynet-eval-pages", type=int, default=220)
    args = ap.parse_args()
    build(args)


if __name__ == "__main__":
    main()
