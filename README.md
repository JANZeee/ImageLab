# ImageLab

English · [简体中文](README.zh-CN.md)

**ImageLab generates and edits game screenshots and turns images and short videos into labeled datasets.** Start with a screenshot or a generated scene, compare versions, and inspect the labels on the exact frame you plan to export.

## Download ImageLab

| Platform | Portable ZIP | Checksum | Setup |
| --- | --- | --- | --- |
| Windows x64 | [Download x64 · 0.18.6](https://github.com/JANZeee/ImageLab/releases/download/v0.18.6/RAZERImageLab-0.18.6-windows-x64.zip) | [SHA-256](https://github.com/JANZeee/ImageLab/releases/download/v0.18.6/RAZERImageLab-0.18.6-windows-x64.sha256) | [Windows guide](docs/quickstart.en.md) |
| Mac · Apple silicon | [Download arm64 · 0.18.5](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-arm64.zip) | [SHA-256](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-arm64.zip.sha256) | [Mac guide](docs/macOS.md) |
| Intel Mac | [Download x86_64 · 0.18.5](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-x86_64.zip) | [SHA-256](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-x86_64.zip.sha256) | [Mac guide](docs/macOS.md) |

**On macOS 14 or later**, check **Apple menu → About This Mac**. Choose arm64 for an M-series chip or x86_64 for Intel. Verify the checksum, extract the ZIP and double-click `Start ImageLab.command`. Keep Terminal open. Python and FFmpeg are included.

**On Windows**, extract the entire ZIP and run `RAZERImageLab.exe`. FFmpeg is included. The setup wizard checks your environment, helps you download local models or import offline packs, then lets you test and save an API connection. Skip the API step to try the offline YOLO example in `START-HERE.html`. Reopen the wizard from **API & Model Settings**.

The builds are unsigned and the Mac builds are not notarized. Check the SHA-256 before opening. [Windows 0.18.6 release notes](docs/release-0.18.6.md) · [Windows acceleration](docs/local-video-acceleration.md)

**[Model manager](docs/model-manager.md)** · Install weights in **API & Model Settings → Local models**. For offline use, download a separate pack for [people](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/ImageLab-0.18.5-people.zip), [English OCR](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/ImageLab-0.18.5-ocr.zip) or [depth](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/ImageLab-0.18.5-depth.zip).

![ImageLab workbench showing a reviewed player box, OCR overlays and perception previews on a storm survival scene](docs/images/workbench.webp)

*Vesper Ash Relay, an original synthetic scene. The Labels panel shows OCR, player boxes and estimated depth and segmentation for the edited frame.*

[Quick start](#quick-start) · [Video annotations](#video-annotations) · [How the harness works](#how-the-harness-works) · [Original games](#eight-original-game-concepts) · [What you can export](#what-you-can-export) · [Benchmark](#benchmark)

## Quick start

For a portable build, use the [Mac guide](docs/macOS.md) or [Windows guide](docs/quickstart.en.md). For a Mac source checkout, follow the [Mac launch instructions](docs/macOS.md#source-checkout) to include local OCR.

Use Python 3.11+ and uv. In a new terminal, clone the repository and start the workbench.

```powershell
git clone https://github.com/JANZeee/ImageLab.git
cd ImageLab
uv sync --locked
uv run --locked RAZERImageLab --runs-dir ./runs
```

Open the local address printed in the terminal. The [bundled examples](datasets/pairs.json) include 14 original procedural before-and-after pairs for offline review. For cloud generation, model-assisted editing and automatic text review, connect a provider in **API & Model Settings**.

1. Choose **New task**, then upload a screenshot or generate a scene from a prompt.
2. Edit a HUD value, place an object or remove it with a point, box or mask. Use the compare slider or difference view to inspect what changed.
3. Open **Labels** to inspect OCR, HUD values, player boxes and available perception layers. Use **Review** for the human decision.
4. Download a single frame and its labels, or use training export to check which samples qualify for a particular task.

### Models and providers

- **Google Gemini** and **OpenAI** offer image and vision roles. **DeepSeek** is available for vision roles when the account lists a supported Flash model.
- **OpenAI Compatible** takes a base URL (including the API path), a vision model ID and an optional image model ID. The service must accept inline images and JSON output at `/chat/completions`. Drawing requires `/images/generations` and `/images/edits` with base64 PNG output. Use HTTPS or loopback HTTP.
- Connect each service separately, then select models for generation, editing, removal, planning, review and recheck. Save to apply to new jobs. Screenshots are sent to the services selected for those roles.
- On macOS and Windows, enter keys in the workbench. Alternatively, set `GEMINI_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` or the pair `IMAGELAB_BASE_URL` and `IMAGELAB_API_KEY` before launch, then test the connection.

### Plan people before generation

Specify a visible count such as “four pedestrians” in a gameplay prompt. Expand **Generation plan** to check the layout. You can also place 1–8 boxes manually, resize them and choose each role. **Off** disables planning. Text coordinates are the default. For tighter placement, select **Guide placement with a silhouette image**. This sends a synthetic pose guide with the original request and may influence posture.

In **Automatic annotations**, compare planned boxes with independently reviewed detections. A match needs a compatible role and IoU of at least 0.5. The ZIP stores the plan and measured boxes separately in `people-layout.json`. Uncertain coverage holds back YOLO export. `people_yolo/` covers visible people, including pedestrians. `yolo/` is reserved for verified players.

### Keep the same labels across image edits

When you upload or generate an image, **Auto-discover** finds objects and text in the scene. Choose **Custom prompt** to narrow the scope. For example, write “Label pedestrians, road vehicles and vending machines. Transcribe legible storefront signs. Exclude trains and HUD text.” The annotation prompt never goes to the drawing model. Both modes use a vision model and an independent review request, which may incur API charges.

Each edit inherits the rules and measures the new image again. To change the rules for every version, open **Data labels → Automatic annotations → Task labels**. **Use preset** keeps the fixed categories from **API & Model Settings**. Regular OCR and HUD readings stay separate from the requested scene text.

The image and annotations ZIP stores the prompt, text and review results in `discovery.json` for discovery tasks. `targets.json` contains measured boxes and cross-version IDs. Check each task’s class list before combining datasets. `targets_yolo/` is included only when coverage and links pass review.

For local English OCR, add `--extra ocr` to both uv commands above. Install PP-OCR from **Local models** or set `RAZERIMAGELAB_OCR_MODELS` to a compatible directory. Choose PP-OCR under **Automatic annotations**. HUD interpretation and review may still use cloud services. [Setup and compatibility](docs/model-manager.md)

### Verify edits and match references

Text is the default. In **Generate scene**, choose **Use reference image → Find a game reference** to preview a match and its source. ImageLab checks the game and page, then looks for a suitable reference in the library, enabled game memory or supported public galleries. A publisher screenshot can guide rendering and color. Its numbers and promotional camera angle are excluded from the brief. Unsupported pages fall back to the text prompt. Gallery lookups use a fixed list of sources and do not send your prompt to the store.

Open the generation plan to see the checklist. The existing reviewer checks each clause, then ImageLab compares supported counts and values with the final annotations. The image export stores the result in `manifest.json` under `acceptance`. For precise edits, start the instruction with `bbox_xyxy=[left,top,right,bottom]` in original image pixels. ImageLab also protects a single HUD value when prior OCR and HUD labels agree. Unconfirmed detections remain reviewable.

For an optional two-candidate edit, use `python -m game_edit edit input.png --intent "Change speed from 143 to 128" --compare-two`. This can bill two drawings and two reviews. The workbench never starts this experiment automatically. Set `IMAGELAB_HARNESS=legacy` before starting the server to disable these enhancements without migrating saved cases.

### Usage and cost

Open **API & Model Settings → API Usage and Price** to see recorded model calls, token counts and estimated costs. Missing usage or pricing information can make this total incomplete. Check the provider invoice for actual charges.

### Task center

Open **Task center** in the sidebar to track background work by image version or video. Expand a row to inspect completed steps, waiting reasons and frame counts. **Cancel** stops a queued step immediately or lets in-flight inference reach a checkpoint. **Retry** reuses valid results for the same input. Image processing can incur model charges. For a submitted video request, **Resume poll** checks an existing operation without submitting a new order.

Submit an upload, generation or edit and select **View in task center** to leave the dialog. If a check stops after the image is saved, resume from that image. If the provider's response is unknown, check its records before submitting another request.

Once processing settles, ImageLab checks each new image version locally. Click **Check data** or the result to inspect RGB, boxes, OCR, HUD, depth, masks and edit pairs. An integrity pass does not certify label accuracy. Training exports apply checks for the selected use, then read the ZIP back before download.

**Auto** adjusts admission based on local capacity. **Eco** admits one scheduled step at a time. **Queue controls** pauses or resumes individual image queues across packs. [Operations and recovery guide (Chinese)](docs/backend-operations.zh-CN.md)

[View the offline test in the desktop workbench](docs/images/task-center.en.png)

### Batch studio

Open **Batch studio** in the sidebar. Start with a brief, select existing images, or import a [CSV](docs/examples/image-batch.csv), XLSX, or JSON file. A batch holds up to 100 items. Each item can have up to two edits, each based on the previous result.

Preview the prompts, model choices and estimated cost locally before you start. Set a draw limit or a USD budget to pause new steps. A running step can still incur charges. Resume after a restart, inspect each version, and export the results for a training task. For approved-only edit pairs, both images must pass review.

Back up the workspace before upgrading. The upgraded queue needs 0.17 or later. [Batch guide in Chinese](docs/batch-production.zh-CN.md)

### Dataset releases

Open **Asset library → Export training data**. Select a purpose and run preflight to see eligible samples, split counts and estimated volumes. **Start export** runs in the background. You can cancel or retry in **Task center**. **Recent releases** lists manifests and downloadable ZIPs. Each volume holds up to 384 MiB of source assets.

The first verified release pins related samples to the same split within that pack. Earlier ZIPs are not registered automatically. Back up both the workspace and dataset before moving to another computer. The Windows build includes an offline tool. Run `.\RAZERImageLab.exe workspace --help` for the commands.

### Video annotations

Choose **Generate video**, enter a prompt and optionally attach a reference. Video generation uses your Google Gemini connection and may incur charges. Once the clip is ready you can preview or download it immediately. No frame analysis starts until you select at least one layer and click **Start analysis**.

Select people and tracks, OCR boxes, relative depth, or semantic and instance masks in any combination. Processing runs locally and may download model weights on first use. After a restart, ImageLab resumes interrupted analysis for the selected layers and reuses completed frames. Switching back to a completed combination for the same clip reuses the saved export. A new combination may recompute shared layers.

**Export dataset** contains the original and preview MP4s, a manifest, and RGB and JSON for each frame, plus only the layers you selected. Depth is relative (float32 NPY), masks use frame-local IDs (PNG), and boxes use exclusive right and bottom coordinates. Extracting a single frame creates a separate image task whose automatic annotations can use cloud APIs.

On macOS, video text recognition uses local PP-OCR. On Windows, Windows OCR reads each frame. With local PP-OCR configured, ImageLab also redetects text periodically and reads tracked regions between scans. The review step checks the current glyphs against nearby frames. Only `ocr` contains accepted text. Entries in `ocr_review` need inspection. The `temporal` field records supporting frame indices for recovered words.

Select **both people and segmentation** to recover missing person masks. ImageLab uses motion and current pixels, plus depth if selected, to fill unlabeled areas only. Filter out `mask_source: "temporal"` in the per-frame labels if you only want direct model predictions. You can find the reference frame in the instance's `anchor_index`. Previously exported videos keep their saved results.

[Try the image and video smoke tests](experiments/game-coverage-20/media-study.md)

### Reproduce the live demo

Keep the workbench running. On macOS and Windows, open **API & model settings**, enter your Gemini key, run the connection test and save the model choices. You can also set `GEMINI_API_KEY` before starting the workbench. To match the example, select `gemini-nano-banana-3` for generation and editing, `gemini-4-argon` for planning and rechecks, and `gemini-3.1-flash-lite` for review. Available models depend on your account.

Run this command in a second terminal at the repository root. Each run creates a new task and uses your Gemini quota. The first run also downloads and verifies Depth Anything V2 and MaskFormer weights from Hugging Face for local CPU inference.

```powershell
uv run --locked python experiments/game-coverage-20/run_demo.py
```

The [demo](experiments/game-coverage-20/run_demo.py) generates a scene, edits the filter level, waits for automatic annotations and reopens both exports. Look in the printed `runs/vesper-…` directory for `dataset.zip`, `readback.json`, prompts and model IDs. The check validates frame identity, label coordinates, map files and edit lineage. Inspect the visible numbers and player coverage in **Vesper Ash Relay**. Model outputs can vary between runs.

## How the harness works

Start with an upload or a generated image. **Auto-discover** finds objects and text. For a narrower task, choose **Custom prompt** or **Use preset**. The drawing model never receives the annotation prompt. After each edit, ImageLab applies the same rules to the new pixels and measures the boxes again.

![ImageLab workflow showing task-level annotation rules, the edit and review loop, optional video analysis, batch jobs and dataset checks](docs/images/imagelab-architecture.en.png)

[Full-size diagram](docs/images/imagelab-architecture.en.png) · [Image annotation flow (SVG)](docs/harness-data-workflow.en.svg) · [Diagram source](scripts/render_harness_workflow.py)

- **Images.** The [page plan](game_edit/page_plan.py) guides reference selection and determines whether depth and segmentation apply. [Scene discovery](game_edit/annotation_discovery.py) checks candidates in a separate review pass. [OCR and HUD readings](game_edit/frame_annotations.py) stay separate from the requested scene text.
- **Video and batches.** Preview the clip first. [Frame analysis](game_edit/video_frames.py) runs only after you select layers and start it. [Batch studio](game_edit/batch_jobs.py) runs the image workflow for up to 100 items, with up to two edits per item.
- **Review and export.** Correct a label on the same image or edit the pixels to create a new version. [Human review](game_edit/human_review.py) is optional. [Training preflight](game_edit/training_export.py) checks each purpose separately, so a missing mask need not exclude an otherwise valid HUD reading.

## One scene, two versions

![Before and after crops of the same frame showing FILTER changing from 64 percent to 48 percent while WATER remains at 82 percent](docs/images/hud-edit.webp)

This example was captured from a fresh Nano Banana 3 run on ImageLab 0.13.0. Both 1344 × 756 frames were exported and read back. Image hashes, source lineage and map dimensions passed the archive checks.

| Annotated output | Generated frame | Edited frame |
| --- | --- | --- |
| `FILTER` OCR value | `64%` | `48%` |
| `WATER` OCR value | `82%` | `82%` |
| Player candidates supported by review | 1 of 2 | 1 of 2 |
| Relative depth, semantic and instance maps | Available | Available |

Both archives include the player review record. The uncertain second candidate kept both frames below the threshold for a player YOLO file.

![The edited scene beside its relative depth map, semantic segmentation and instance segmentation](docs/images/perception.webp)

Relative depth and masks are model estimates. The package records which layers are available and which pixels are valid for training. Screens that consist entirely of menus or HUD are handled by the page policy. [Annotation details](docs/multimodal-annotations.zh-CN.md)

## Eight original game concepts

Peel a shadow from a wall to make a bridge, or unpick rain from one valley and sew it into another. ImageLab generated these eight scenes with Nano Banana 3, using one prompt per scene and no reference images.

[![Impossible Controls, eight original game concepts with a description of each interaction](docs/images/impossible-controls.jpg)](docs/images/impossible-controls-full.jpg)

[Full-size gallery](docs/images/impossible-controls-full.jpg) · [All 14 prompts](experiments/game-coverage-20/original-studies/prompts.md) · [Results and replay instructions](experiments/game-coverage-20/original-studies/README.md)

Seven of eight scenes passed visual review. Two produced empty semantic masks, so ImageLab blocked their annotation exports. A [separate test on six game scenes](docs/images/six-scenes-annotations.jpg) checked 36 numeric values at specific locations. OCR matched 33 and verified HUD labels matched 29. The racing and MOBA maps in that comparison come from diagnostic reruns.

## What you can export

| Export | Contents |
| --- | --- |
| **Image and annotations** | Final RGB, localized OCR, HUD fields, player records and confidence or review evidence. A player YOLO file is included when its coverage meets the export criteria. |
| **Perception dataset** | Shape-aligned relative depth, semantic classes and instance IDs where applicable, with validity masks, previews and a manifest. |
| **Human-reviewed dataset** | Accepted labels for a frame or pack in YOLO, COCO or native JSON. |
| **Training export** | Preflight and package samples by purpose, including detection, HUD OCR, depth, segmentation and edit pairs. Related versions stay in the same data split. |

[File formats and coordinate conventions](docs/data-exports.md)

## Benchmark

The fictional game study ran the same 20 prompt pairs with Nano Banana 2.1 and 3. Each model generated its own source frames. RGB change was measured outside the independently located target widget and summarized across pairs on a 0–255 scale.

| Result | Nano Banana 2.1 | Nano Banana 3 |
| --- | ---: | ---: |
| Exported frames validated | 40/40 | 40/40 |
| Target text localized automatically | 39/40 | 40/40 |
| Verified HUD fields | 120 | 170 |
| Median mean RGB difference outside the target | 3.24 | 1.12 |

Scene and label quality vary across inputs. These results measure archive consistency and edit preservation on this prompt set. [Method and reproduction commands](experiments/game-coverage-20/README.md) · [Recorded results](benchmarks/fictional-game-coverage.json)

## Project layout

| Path | What lives there |
| --- | --- |
| [`game_edit/`](game_edit/) | Local service, generating and editing, annotation queues, review and dataset export |
| [`frontend/`](frontend/) | Workbench controls and English and Chinese translations |
| [`datasets/`](datasets/) | Original offline examples, edit masks and their manifest |
| [`experiments/`](experiments/) and [`benchmarks/`](benchmarks/) | Reproduction scripts and saved evaluation summaries |
| [`tests/`](tests/) | Python and frontend checks |

```powershell
uv run --locked python -m unittest discover -s tests
node --test tests/frontend/*.test.cjs
uv run --locked python scripts/build_ui.py --check
uv run --locked python scripts/smoke_image_pipeline.py --out runs/p0-http
uv run --script scripts/smoke_discovery_ui.py --browser msedge
uv run --locked python scripts/smoke_batches.py --out build/check-batches
uv run --script scripts/smoke_batch_ui.py --browser msedge --out build/check-batch-ui
uv run --script scripts/smoke_training_jobs.py --browser msedge --out build/release-check
uv run --locked python scripts/smoke_dataset_releases.py
```

Generated runs, real gameplay recordings, model weights and credentials live outside the repository. Tests that depend on optional research datasets skip when those fixtures are absent.
