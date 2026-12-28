# Circled table structure

Honeycomb uses `tinylens/table-structure-detector-small` to read the rows and
columns of the single table inside an authorized circled crop. The model is an
object detector only: it returns table, row, column and header boxes. Honeycomb
then projects the already-authorized OCR boxes into the crop and assigns their
text to the intersecting grid cells. No screenshot pixels or OCR text leave the
local process for this step.

The bundled runtime artifact is `model_quantized.onnx` (int8, about 14 MB,
SHA-256 `203c75c9bd7559b7eae5104259318bd1552e0f9ea3917caeed0534c3cca66cd7`),
copied from <https://huggingface.co/tinylens/table-structure-detector-small>.
Model weights are Apache-2.0; see `LICENSE`. The upstream model was trained on
PubTables-1M and PubTables-v2. It expects one closely cropped table, which is
the Lens circle use case; it is not a page-level table detector.

Inference is optional and lazy, matching the crop classifier. Install the
runtime packages with:

```sh
python3 -m pip install --user numpy pillow onnxruntime
```

Set `HONEYCOMB_TABLE_STRUCTURE=0` to disable reconstruction. If the packages,
artifact, detector output, or OCR-grid evidence are unavailable, Honeycomb keeps
the previous loose-OCR lesson path unchanged.

Known bridge limitation: Apple Vision commonly exposes line-level boxes rather
than glyph boxes. When one OCR line spans several columns, token centers are
approximated from character positions so words stay whole. Large empty cells,
wide inter-column gaps and unevenly spaced fonts can still assign a token to
the neighboring cell; cell-level OCR fragments avoid that approximation.
