# Honeycomb Lens

Circle a passage, equation, or diagram on your Mac. Honeycomb Lens opens an
explanation beside it, so you can check the answer against the original.
When the explanation includes a control, you can change the diagram without
another model request.

For example, why do two waves sometimes cancel each other out? In this
sample lesson, the top graph shows two waves of equal amplitude. The bottom
graph adds their heights at each point.

<p>
  <img src="render-review/v2-showcase/wave_in_phase.png" width="270" alt="With both waves in phase, their peaks line up and the combined amplitude is 2.">
  <img src="render-review/v2-showcase/wave_cancelled.png" width="270" alt="Half a turn apart, each peak meets a trough and the combined wave is flat.">
</p>

## Try the wave lesson in a browser

You need Python 3 and a browser. This replay uses a [saved lesson](fixtures/canvas/lesson/flagship/physics_wave_living.json).
It doesn't capture your screen or call a model.

1. Use a clean checkout without secrets. The file server exposes the entire
   directory to local clients. Start it from the repository root:

   ```sh
   python3 -m http.server 8000 --bind 127.0.0.1
   ```

2. Open [Living waves](http://127.0.0.1:8000/lesson_replay.html?fixture=physics_wave_living&editorial=1).
3. If you see a compact card, select **Open lesson**.
4. Move the phase slider from **0** to **0.5** turns. The two waves keep
   moving, but their sum becomes a flat line.
5. To stop the file server, press **Ctrl+C** in the terminal.

## Explain a selection on macOS

Install Python 3 and the Xcode Command Line Tools with Swift 6. Run the
following commands from the repository root.

1. Start Lens with the local lesson planner:

   ```sh
   ./launch_lens.sh --simple-dock --offline-canvas
   ```

2. When macOS prompts you, grant Honeycomb Lens screen recording permission.
   Lens uses Apple Vision to read text on your Mac.
3. Press **Command+Shift+L** and circle a paragraph. If another app uses
   the shortcut, choose **Circle to explain** from the Honeycomb menu.
4. Press **Command+Shift+X** to clear the overlay.

Offline mode uses built-in lessons and disables live model calls. To
generate an explanation for your selection, [connect a model](#connect-a-model).

## Connect a model

Live requests can incur provider charges. Before you start, check
[what leaves your Mac](#control-what-you-share). Choose one provider.

### Use Modal

Lens and `python3 server.py` use Modal by default. Create the directory
`~/.config/honeycomb` if it doesn't exist. Save your deployment settings
in `~/.config/honeycomb/modal.json`:

```json
{
	"host": "deployment.region.modal.direct",
	"model": "your-model-id",
	"key": "your-deployment-key"
}
```

Replace all three values. Use the bare hostname without `https://` or a
path. Keep the key outside the repository. Start Lens with Quick Brief
for short explanations of circled selections:

```sh
chmod 600 ~/.config/honeycomb/modal.json
./launch_lens.sh --simple-dock --quick-brief --port 8877
```

### Use Fireworks Nexus

Set `NEXUS_API_KEY` in your shell environment. To use automatic model
selection, run:

```sh
./launch_lens.sh --simple-dock --quick-brief --nexus-model auto --port 8878
```

### Check the running server

Quitting Lens leaves the local server running. If you change providers or
launch options, choose an unused port. To check the Modal example, run:

```sh
curl -fsS http://127.0.0.1:8877/api/health
```

Look for `"provider": "modal"` and `"quick_writer": "brief"`. The health
check reports the server configuration. It doesn't test a model request.
For all launch options, run `./launch_lens.sh --help`.

## Control what you share

- **Circle to explain** can send your question and text from the selection
  to the provider. Canvas v2 can also send the selected image when you draw
  on it or Lens finds no readable text.
- **Explain screen** can send a full screenshot and recognized text.
  Leave **Watch for changes** off to prevent automatic requests when the
  screen changes.
- **Guided tour** can click and scroll in other apps if you grant
  Accessibility permission. You don't need that permission to circle text.
- Browser voice input can use a remote speech service. The reader and the
  Chrome extension can send article text, selections, and transcripts to
  the configured model provider.
- The optional `--jev-thinking` flag can send your question and selected
  text to OpenRouter. The separate [build audit](nexus_build_swarm.py)
  sends source code and can capture a live screenshot. Neither is part
  of the offline demo.

## Use the web reader or Chrome extension

After you configure a provider, start the application server on its default
port. This is a different server from the file server for the wave replay.

```sh
python3 server.py
```

For Fireworks, run `HONEYCOMB_PROVIDER=nexus python3 server.py` instead.
Open the [article reader](http://127.0.0.1:8765/), [screen studio](http://127.0.0.1:8765/screen),
or [diagram gallery](http://127.0.0.1:8765/gallery).

To use the Chrome extension with your own articles:

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Choose **Load unpacked** and select the [extension directory](extension/).
3. Copy the extension ID. Generate a private pairing token:

   ```sh
   python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
   ```

4. Set `HONEYCOMB_EXTENSION_ID` and `HONEYCOMB_EXTENSION_TOKEN` in the
   server environment. Restart the application server on port `8765`.
5. In the extension popup, enter the same **Pairing token** and choose
   **Save**. Open an article and choose **Illustrate Negative Space**.

## Work on Honeycomb

The [macOS app](macos/HoneycombLens.swift) captures the selection.
The [Python server](server.py) routes the request. For Canvas v2, the
[planner](lesson_planner.py) requests a structured lesson. The
[lesson contract](lesson_contract.py) checks the records before the
[renderer](lesson_runtime.js) draws the diagram and handles its controls.
These checks validate structure, not factual accuracy.

The optional crop-type classifier uses a small local ONNX model to decide
whether a circled crop is mostly readable text or whether the image pixels are
also needed. It runs only on the crop the user explicitly circled. To enable it
in a development install, install its runtime packages in the Python
environment used by `server.py`:

```sh
python3 -m pip install --user numpy pillow onnxruntime
```

The classifier is optional: without those packages or the model artifact,
Honeycomb keeps the previous OCR-only routing behavior. Set
`HONEYCOMB_CROP_CLASSIFIER=0` to disable it. Training and evaluation are
reproduced from public/synthetic data with
[crop_classifier/training/README.md](crop_classifier/training/README.md).

When the classifier identifies a circled table, the bundled
`tinylens/table-structure-detector-small` ONNX model reconstructs its rows and
columns locally and the planner receives them as a structured `{title, header,
rows}` table. It uses the same optional runtime packages, runs only on the
authorized crop, and falls back to the previous loose-OCR path when unavailable
or uncertain. Set `HONEYCOMB_TABLE_STRUCTURE=0` to disable it. Model details
and provenance are in [table_structure/README.md](table_structure/README.md).

Run the Python and JavaScript tests from the repository root. The JavaScript
tests require Node.js.

```sh
python3 -m unittest discover -q
node --test tests/canvas/*.test.mjs
```

See the [Canvas v2 design](docs/LENS_GENERATIVE_DIAGRAMS.md),
[Quick Explain experiments](docs/LENS_QUICK_EXPLAIN_RESULTS.md), and
[evaluation guide](docs/canvas-evaluation.md) for implementation details
and test methods.
