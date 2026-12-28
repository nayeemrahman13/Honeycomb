"""Evaluate routing/classification baselines on the held-out public cases.

Reports two different things, deliberately not conflated:
1. Honeycomb's current binary routing rule (approximated with OCR presence):
   attach pixels only when OCR finds no text or user ink is already known.
2. Open zero-shot vision-language classifiers (CLIP/SigLIP) on the seven-way
   crop-type task.
"""

import argparse
import csv
import json
import statistics
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from crop_classifier.labels import LABELS, LABEL_TO_ID, PIXELS_REQUIRED
from crop_classifier.training.train import eval_image_transform, metrics_from_probs

PROMPTS = {
    "table": "a cropped screenshot of a data table with rows and columns",
    "chart": "a cropped screenshot of a chart or graph with axes",
    "equation": "a cropped screenshot of a mathematical equation or formula",
    "diagram": "a cropped screenshot of an explanatory diagram, flowchart, or technical schematic",
    "ink": "a cropped screenshot of handwritten ink strokes or doodles",
    "text": "a cropped screenshot of ordinary paragraph text",
    "mixed": "a cropped screenshot containing several kinds of content such as text with a chart table equation diagram or ink annotation",
}


def read_eval_rows(root):
    with (Path(root) / "manifest.csv").open() as f:
        return [r for r in csv.DictReader(f) if r["split"] == "real_eval"]


def alnum_count(text):
    return sum(ch.isalnum() for ch in (text or ""))


def current_honeycomb_baseline(rows, root, input_size=224):
    """Approximate today's crop routing on cases with no user-drawn ink.

    Apple Vision is macOS-only, so this uses Tesseract solely as an OCR-present
    proxy. The comparison is binary attach/don't-attach, not seven-way
    classification; today's app has no crop-type classifier.
    """
    try:
        import pytesseract
    except Exception as exc:
        return {"error": "pytesseract unavailable: %s" % exc}
    ytrue=[]; attach=[]; ocr_counts=[]
    start=time.time()
    for row in rows:
        img=Image.open(Path(root)/row["path"]).convert("RGB")
        # OCR engines slow down on very large inputs; 900px is enough for a
        # presence/absence routing proxy.
        scale=min(1.0, 900/max(img.size))
        if scale < 1.0:
            img=img.resize((max(1,int(img.size[0]*scale)),max(1,int(img.size[1]*scale))),Image.Resampling.BILINEAR)
        try:
            text=pytesseract.image_to_string(img)
        except Exception:
            text=""
        count=alnum_count(text)
        ocr_counts.append(count)
        has_ocr=count>=3
        # In the eval set there is no separate user-drawn ink layer. Today's
        # binary rule then reduces to: attach only when OCR found no blocks.
        attach.append(not has_ocr)
        ytrue.append(PIXELS_REQUIRED[row["label"]])
    ytrue=np.array(ytrue,dtype=bool); attach=np.array(attach,dtype=bool)
    tp=int((attach & ytrue).sum()); fp=int((attach & ~ytrue).sum())
    fn=int((~attach & ytrue).sum()); tn=int((~attach & ~ytrue).sum())
    return {
        "name":"honeycomb-current-ocr-proxy",
        "note":"binary routing only; Tesseract approximates OCR-block presence, no user-ink cases",
        "precision":tp/max(1,tp+fp),"recall":tp/max(1,tp+fn),"accuracy":(tp+tn)/max(1,len(ytrue)),
        "tp":tp,"fp":fp,"fn":fn,"tn":tn,
        "median_ocr_alnum":statistics.median(ocr_counts) if ocr_counts else 0,
        "seconds":time.time()-start,
    }


def feature_tensor(out):
    if torch.is_tensor(out):
        return out
    for name in ("pooler_output", "image_embeds", "text_embeds"):
        value = getattr(out, name, None)
        if torch.is_tensor(value):
            return value
    value = getattr(out, "last_hidden_state", None)
    if torch.is_tensor(value):
        return value.mean(dim=1)
    raise TypeError("unsupported feature output type %s" % type(out).__name__)


def eval_clip(rows, root, model_name, input_size=224, batch_size=8):
    from transformers import AutoProcessor, AutoModel
    processor=AutoProcessor.from_pretrained(model_name)
    model=AutoModel.from_pretrained(model_name)
    model.eval()
    device=torch.device("cpu")
    with torch.inference_mode():
        text=processor(text=[PROMPTS[l] for l in LABELS],return_tensors="pt",padding=True)
        text_out=model.get_text_features(**text) if hasattr(model,"get_text_features") else model.get_text_features(text["input_ids"],text["attention_mask"])
        text_emb=F.normalize(feature_tensor(text_out),dim=-1)
    probs=[]; gold=[]; lat=[]
    for start in range(0,len(rows),batch_size):
        batch=rows[start:start+batch_size]
        imgs=[]
        for row in batch:
            img=Image.open(Path(root)/row["path"]).convert("RGB")
            imgs.append(img)
            gold.append(LABEL_TO_ID[row["label"]])
        inputs=processor(images=imgs,return_tensors="pt")
        t0=time.time()
        with torch.inference_mode():
            img_out=model.get_image_features(**inputs)
            img_emb=F.normalize(feature_tensor(img_out),dim=-1)
            scale=model.logit_scale.exp() if hasattr(model,"logit_scale") else torch.tensor(100.0)
            logits=(scale*img_emb@text_emb.T).cpu()
            p=F.softmax(logits,dim=1).numpy()
        dt=(time.time()-t0)*1000/len(batch)
        lat.extend([dt]*len(batch))
        probs.append(p)
    metrics=metrics_from_probs(np.array(gold),np.concatenate(probs))
    params=sum(p.numel() for p in model.parameters())
    metrics.update({
        "name":model_name,
        "median_latency_ms_cpu":statistics.median(lat),
        "parameters":params,
        "approx_fp32_size_bytes":params*4,
        "model_note":"zero-shot prompts; no training on this task",
    })
    return metrics


def eval_mobileclip_s0(rows, root, checkpoint, batch_size=8):
    """Evaluate Apple's MobileCLIP-S0 from a caller-supplied checkpoint.

    The checkpoint and Apple's implementation are not redistributed here; the
    training README explains how to fetch them for reproduction.
    """
    import mobileclip
    model, _, preprocess = mobileclip.create_model_and_transforms("mobileclip_s0", pretrained=checkpoint)
    tokenizer = mobileclip.get_tokenizer("mobileclip_s0")
    model.eval()
    with torch.inference_mode():
        text = tokenizer([PROMPTS[l] for l in LABELS])
        text_emb = F.normalize(model.encode_text(text), dim=-1)
    probs=[]; gold=[]; lat=[]
    for start in range(0,len(rows),batch_size):
        batch=rows[start:start+batch_size]
        imgs=[]
        for row in batch:
            imgs.append(preprocess(Image.open(Path(root)/row["path"]).convert("RGB")))
            gold.append(LABEL_TO_ID[row["label"]])
        x=torch.stack(imgs)
        t0=time.time()
        with torch.inference_mode():
            img_emb=F.normalize(model.encode_image(x),dim=-1)
            p=F.softmax(100.0*img_emb@text_emb.T,dim=1).cpu().numpy()
        dt=(time.time()-t0)*1000/len(batch)
        lat.extend([dt]*len(batch))
        probs.append(p)
    metrics=metrics_from_probs(np.array(gold),np.concatenate(probs))
    params=sum(p.numel() for p in model.parameters())
    metrics.update({
        "name":"apple/MobileCLIP-S0 zero-shot fp32",
        "median_latency_ms_cpu":statistics.median(lat),
        "parameters":params,
        "approx_fp32_size_bytes":params*4,
        "model_note":"zero-shot prompts; Apple checkpoint/implementation not redistributed; license terms should be reviewed before redistribution",
    })
    return metrics


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--data",required=True)
    ap.add_argument("--out",required=True)
    ap.add_argument("--input-size",type=int,default=224)
    ap.add_argument("--clip-models",default="openai/clip-vit-base-patch32")
    ap.add_argument("--mobileclip-checkpoint",default=None,help="optional local mobileclip_s0.pt checkpoint")
    ap.add_argument("--skip-current",action="store_true")
    ap.add_argument("--skip-clip",action="store_true")
    args=ap.parse_args()
    rows=read_eval_rows(args.data)
    result={"rows":len(rows),"current":None,"zero_shot":[]}
    if not args.skip_current:
        print("evaluating current Honeycomb routing proxy",flush=True)
        result["current"]=current_honeycomb_baseline(rows,args.data,args.input_size)
        print(json.dumps(result["current"],indent=2),flush=True)
    if not args.skip_clip:
        for name in [x.strip() for x in args.clip_models.split(",") if x.strip()]:
            print("evaluating",name,flush=True)
            try:
                m=eval_clip(rows,args.data,name,args.input_size)
                result["zero_shot"].append(m)
                print(json.dumps({"model":name,"macro_f1":m["macro_f1"],"accuracy":m["accuracy"],"latency":m["median_latency_ms_cpu"]},indent=2),flush=True)
            except Exception as exc:
                result["zero_shot"].append({"name":name,"error":str(exc)})
                print("ERROR",name,exc,flush=True)
    if args.mobileclip_checkpoint:
        print("evaluating apple/MobileCLIP-S0",flush=True)
        try:
            m=eval_mobileclip_s0(rows,args.data,args.mobileclip_checkpoint)
            result["zero_shot"].append(m)
            print(json.dumps({"model":"apple/MobileCLIP-S0","macro_f1":m["macro_f1"],"accuracy":m["accuracy"],"latency":m["median_latency_ms_cpu"]},indent=2),flush=True)
        except Exception as exc:
            result["zero_shot"].append({"name":"apple/MobileCLIP-S0","error":str(exc)})
            print("ERROR apple/MobileCLIP-S0",exc,flush=True)
    Path(args.out).parent.mkdir(parents=True,exist_ok=True)
    Path(args.out).write_text(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
