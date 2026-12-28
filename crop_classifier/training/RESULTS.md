# Circled-content classifier report

Data: public benchmark crops plus generated synthetic crops; no Honeycomb user highlights, chats, screenshots, or history.

## Dataset counts

| split | label | rows |
|---|---:|---:|
| real_eval | chart | 100 |
| real_eval | diagram | 70 |
| real_eval | equation | 100 |
| real_eval | ink | 100 |
| real_eval | mixed | 100 |
| real_eval | table | 100 |
| real_eval | text | 100 |
| train | chart | 2000 |
| train | diagram | 1644 |
| train | equation | 2000 |
| train | ink | 2000 |
| train | mixed | 2900 |
| train | table | 2000 |
| train | text | 2000 |

## Held-out real-case comparison

| model | macro-F1 | accuracy | pixels recall | pixels precision | median/CPU latency | size |
|---|---:|---:|---:|---:|---:|---:|
| Honeycomb today (OCR proxy; binary only) | — | — | 30.2% | 99.4% | OCR-bound | built in |
| zero-shot `openai/clip-vit-base-patch32` | 61.9% | 65.8% | 91.1% | 98.9% | 78.3 ms | 605.1 MB |
| zero-shot `apple/MobileCLIP-S0 zero-shot fp32` | 60.6% | 63.9% | 89.5% | 98.3% | 29.0 ms | 215.2 MB |
| supplied zero-shot `MobileCLIP-S0 benchmark-session estimate` | — | 83.3% top-1 | — | — | 28.0 ms | 215.0 MB |
| supplied zero-shot `CLIP ViT-B/32 benchmark-session estimate` | — | 79.2% top-1 | — | — | 55.0 ms | 605.0 MB |
| trained `finetune-mbs224-grouped` | 93.7% | 93.6% | 99.1% | 99.1% | 1.0 ms | 3.7 MB |
| trained `finetune-mbs160-grouped` | 92.1% | 92.1% | 98.8% | 99.1% | 0.6 ms | 3.7 MB |
| trained `mbs224-linear-grouped` | 92.1% | 91.9% | 99.3% | 98.3% | 1.1 ms | 3.7 MB |
| trained `tiny-cnn160-grouped` | 91.1% | 91.2% | 98.4% | 99.5% | 0.2 ms | 0.8 MB |

## Best trained artifact

`finetune-mbs224-grouped` is the selected variant by held-out macro-F1.

| label | precision | recall | F1 | support |
|---|---:|---:|---:|---:|
| table | 85.7% | 90.0% | 87.8% | 100 |
| chart | 98.0% | 97.0% | 97.5% | 100 |
| equation | 99.0% | 100.0% | 99.5% | 100 |
| diagram | 98.5% | 92.9% | 95.6% | 70 |
| ink | 99.0% | 100.0% | 99.5% | 100 |
| text | 95.0% | 96.0% | 95.5% | 100 |
| mixed | 81.4% | 79.0% | 80.2% | 100 |

Confusion matrix rows are true labels in `table, chart, equation, diagram, ink, text, mixed` order:

```json
[
  [
    90,
    0,
    0,
    0,
    0,
    0,
    10
  ],
  [
    0,
    97,
    0,
    0,
    0,
    0,
    3
  ],
  [
    0,
    0,
    100,
    0,
    0,
    0,
    0
  ],
  [
    1,
    0,
    0,
    65,
    1,
    0,
    3
  ],
  [
    0,
    0,
    0,
    0,
    100,
    0,
    0
  ],
  [
    1,
    0,
    1,
    0,
    0,
    96,
    2
  ],
  [
    13,
    2,
    0,
    1,
    0,
    5,
    79
  ]
]
```

## Boat usage

| machine | role | default-size hours |
|---|---|---:|
| `bx_tjkwumu8` | pilot: dataset build, frozen variants, baselines | 2.89 |
| `bx_jh4utpwg` | fine-tune mobilenetv3-small 224 | 1.56 |
| `bx_h4snbr3k` | fine-tune mobilenetv3-small 160 | 1.36 |
| `bx_kyawnqeu` | tiny CNN 160 | 1.36 |
| `bx_v8qwb8pq` | duplicate fine-tune mobilenetv3-small 224 fork; no productive training state (idle leftover) | 4.36 |
| **productive subtotal** |  | **7.16** |
| **metered total** |  | **11.52** |

Rows marked as idle leftovers are included in the metered total but were not useful training or evaluation time.

## Verdict

Training was worth it for this routing task: `finetune-mbs224-grouped` reaches 93.7% macro-F1 versus 61.9% for the best exact existing-model baseline (`openai/clip-vit-base-patch32`), while using 3.7 MB and 1.0 ms CPU inference.
The operational win is larger than the seven-way score: pixels-required recall improves from 30.2% under the current OCR-first routing to 99.1%, so far fewer circled tables/charts/equations lose their pixels.

This is a routing model, not general diagram understanding; the remaining seven-way errors are mostly table/mixed/diagram boundary cases.

## Notes

- The current-app comparison is binary because Honeycomb has no crop-type classifier today; Tesseract is a Linux proxy for Apple Vision OCR-block presence.
- CLIP/SigLIP numbers are zero-shot seven-way classification on the same held-out public crops, with no task-specific training.
- QuickDraw pictograms are a proxy for user ink, not real Honeycomb annotations; no user data was used.
- Rows marked supplied are external benchmark-session measurements on related public-like cases, not this exact held-out set; exact zero-shot rows are the apples-to-apples comparison.
- Trained-artifact latencies use the same-machine fp32 ONNX re-benchmark when its variant name and input size match; otherwise they are per-job measurements.
- Training usefulness is judged on the same held-out real cases, artifact size, CPU latency, and operational complexity.
