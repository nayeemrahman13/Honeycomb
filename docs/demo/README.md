# Honeycomb Lens · Buildathon recording brief

**Show a developer predicting a bug, then proving it in their editor.** Keep the original code visible throughout. A judge should see a question turn into a testable explanation.

## What to borrow from Cua Driver Live

Watch [Zane Chee's 40-second clip](https://x.com/injaneity/status/2134034980720574974) from 0:10 to 0:21. The same inbox stays on screen through both workflows. A confirmation dialog interrupts the sequence, making the agent's stopping behavior visible.

Use that framing for one code example. Change the order of two events while keeping the code fixed. The outcome changes. Then ask which line caused it. A single highlight demonstrates restraint after a rich answer. Keep Cua's footage, benchmarks, and desktop driver out of the submission. They demonstrate a different product.

The [Indie rubric](https://ultra-fast-buildathon.fireworks.ai/rubrics) puts the most weight on user value, then technical execution. Give the learner's result more screen time than agent telemetry. The [submission guide](https://ultra-fast-buildathon.fireworks.ai/what-to-submit) asks for the problem, walkthrough, real input, and favorite Nexus feature. Record your own screen and speak in your own voice. Do not use AI-generated video or narration.

## Rehearse a 75-second take

These are proposed editing beats. Keep the live response at its actual speed. Check the submission form for the current duration limit.

| Time | Show | Explain in your own words |
|---|---|---|
| 0:00–0:07 | Open [cache_race.py](cache_race.py) in a real editor. Point at the deletion. | "I deleted this cache entry. How did the old profile come back?" |
| 0:07–0:18 | Keep the editor visible. Type the question in Lens, then choose **Circle to explain**. Circle the refresh and invalidation functions. | Describe how the selected code becomes a diagram beside the source. Mention the coding agent used during development and the live Modal model. |
| 0:18–0:37 | Step through the read, deletion, and late write. Pause on the assignment. | "This request already has a copy. Deleting the cache entry doesn't cancel the request." Label this a possible execution. |
| 0:37–0:49 | Move deletion after the write. Pause on the empty result, then open **More → Diagnostics**. | "I can replay the race and change the order on my Mac. The model request count stays at one." Use the number shown in your take. |
| 0:49–1:00 | Ask "Which line puts it back?" Show the marked assignment and its local receipt. Run the script in the editor terminal. | "Lens already knows the source line. It answered this follow-up locally." |
| 1:00–1:15 | Keep the two outcomes onscreen. Refer to a real Nexus-assisted build decision. | Use the guide's opening, "My favorite feature about Fireworks Nexus is…" Finish with one specific example you can substantiate. Explain that Lens illustrates a possible order and the Python program independently runs both. |

## Show what costs money

Open **More → Diagnostics** after the first answer. Step through the diagram and swap two events. Reopen Diagnostics before you ask the follow-up. Point out the growing local interaction count and unchanged model request count. The panel resets for each answer. Keep Watch and Guided tour off.

The indicator counts logical Canvas planning requests. Network retries, other features, and the monthly plan are outside that count. Token counts come from the provider. Missing counts appear as unavailable. A local answer uses zero model requests. A new reasoning question can trigger another request.

### Measured example · 18 December 2026

One live Nexus run used text from lines 7–17 of [cache_race.py](cache_race.py) as simulated OCR blocks. The question was "How can a deleted profile come back? Show me a timeline with a stepper and let me swap the delete and the write." This exercised the planner and SVG compiler without desktop capture.

| Action | Model requests | Input tokens | Output tokens |
|---|---:|---:|---:|
| Generate the timeline and controls | 1 | 1,217 | 374 |
| Ask "Which line puts it back?" | 0 | 0 | 0 |

Nexus Auto returned `deepseek-v4p1-flash-1214-ultrafast`. The follow-up marked line 15. Separately, the JavaScript runtime test performed ten control changes including two swaps with network access blocked. Check that any live timeline respects the actual position of the wait before recording.

**Optional cost illustration.** At the [Fireworks Standard serverless rates](https://fireworks.ai/pricing) for DeepSeek V4.1 Flash, the same token volume would cost `(1,217 × $0.30 + 374 × $1.20) / 1,000,000 = $0.0008139` assuming uncached input. This is a hypothetical Standard-tier estimate. The recorded request used Nexus Auto on Ultra-fast. Its actual charge was not reported. Use the request count in the video.

### Compare access prices separately

Public US monthly prices checked on 18 December 2026. The plans include different products, allowances, and services. Existing subscribers may pay nothing extra for a short demo.

| Product | Public access terms |
|---|---|
| Honeycomb Lens | The live demo uses Modal. Check Modal usage for the actual cost. |
| [HeyClicky](https://www.heyclicky.com/) | Limited free use, Pro at $20 per month, and Max at $100 per month with monthly billing. |
| [OpenAI Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) | Regular individual access through [ChatGPT Pro](https://chatgpt.com/pricing/) starts at $100 per month. Eligible users also have a temporary free offer. Active listening draws on shared usage. |

We did not run matched tasks on HeyClicky or Skydive. Avoid percentage savings or a competitor cost per answer. If a judge asks for a comparison, explain which work Lens does on-device and let the live request count demonstrate it.

## Prepare the recording

1. From the repository root, run `python3 docs/demo/cache_race.py`. The two events pause and resume the writer deterministically. The first run prints `old profile`, the second prints `empty`. Hide the output until the reveal.
2. Use a clean desktop and leave a clear margin beside the editor. A 1440 × 900 viewport with about 450 CSS pixels free on the right is a good starting point. Turn off Watch and notifications.
3. Run `./docs/demo/launch.sh` from the repository root. It uses Modal with DeepSeek V4.1 Flash 1214 from `~/.config/honeycomb/modal.json`. Check `http://127.0.0.1:8878/api/health` for Modal, the simple dock and Canvas v2. Override `HONEYCOMB_PORT` if needed. Test the selection twice before recording. The earlier Nexus measurements above apply only to that run.
4. If the model omits the reorder control, ask explicitly to show both event orders. If it still omits the control, use the grounded answer and the two real terminal results. Only describe features that appear in the recording. If a fixture is used in rehearsal, keep it separate from the live demonstration.
5. For one defensible measurement, count app switches between asking and verifying in the recorded take. Alternatively, time gesture release to the first correct explanation across repeated live runs. State the sample size and conditions. Never substitute SVG compile time or synthetic replay timestamps for user wait time.

Keep the recording, test input, and measured results together. Keep private Nexus account screenshots out of the public video. Follow the [official evidence rules](https://ultra-fast-buildathon.fireworks.ai/rules) for submission.
