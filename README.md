# ImageLab

English · [简体中文](README.zh-CN.md)

**ImageLab generates and edits game screenshots and turns images and short videos into labeled datasets.** Start with a screenshot or a generated scene, compare versions, and inspect the labels on the exact frame you plan to export.

![ImageLab workbench showing a reviewed player box, OCR overlays and perception previews on a storm survival scene](docs/images/workbench.webp)

*Vesper Ash Relay, an original synthetic scene. The Labels panel shows OCR, player boxes and estimated depth and segmentation for the edited frame.*

[Quick start](#quick-start) · [Video annotations](#video-annotations) · [How the harness works](#how-the-harness-works) · [What you can export](#what-you-can-export) · [Benchmark](#benchmark)

## Quick start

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
- On Windows, enter keys in the workbench. Alternatively, set `GEMINI_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` or the pair `IMAGELAB_BASE_URL` and `IMAGELAB_API_KEY` before launch, then test the connection.

### Video annotations

Choose **Generate video** and enter a prompt. You can add a reference image. Video generation uses your Google Gemini connection and may incur charges. Once the clip is saved, ImageLab runs local models on each frame. Keep the service open during analysis. The first run downloads model weights. For a clip created before this update, choose **Annotate entire clip**.

Switch between **Original** and **Four panels** at the same playback position. **Export dataset** includes both MP4s, a manifest and one directory per frame. Each frame contains RGB, relative depth (float32 NPY), semantic and instance masks (PNG), and JSON with timestamps, person tracks and OCR. Pixel boxes use an exclusive right and bottom edge. Depth is relative, and track IDs may change after occlusion. OCR uses Windows OCR and lists uncertain readings separately. Frames without an OCR engine are explicitly marked.

### Reproduce the live demo

Keep the workbench running. On Windows, open **API & model settings**, enter your Gemini key, run the connection test and save the model choices. You can also set `GEMINI_API_KEY` before starting the workbench. To match the example, select `gemini-nano-banana-3` for generation and editing, `gemini-4-argon` for planning and rechecks, and `gemini-3.1-flash-lite` for review. Available models depend on your account.

Run this command in a second terminal at the repository root. Each run creates a new task and uses your Gemini quota. The first run also downloads and verifies Depth Anything V2 and MaskFormer weights from Hugging Face for local CPU inference.

```powershell
uv run --locked python experiments/game-coverage-20/run_demo.py
```

The [demo](experiments/game-coverage-20/run_demo.py) generates a scene, edits the filter level, waits for automatic annotations and reopens both exports. Look in the printed `runs/vesper-…` directory for `dataset.zip`, `readback.json`, prompts and model IDs. The check validates frame identity, label coordinates, map files and edit lineage. Inspect the visible numbers and player coverage in **Vesper Ash Relay**. Model outputs can vary between runs.

## How the harness works

- **Plan and generate.** The prompt is classified by page type, such as gameplay, a shop, settings, or results. Use text only or provide a reference. Page type guides which text fields to inspect and whether depth and segmentation apply. [Page planner](game_edit/page_plan.py) · [Reference library](game_edit/reference_library.py)
- **Edit and annotate.** Each edit saves a new frame. Background workers inspect the new image for visible text, HUD values and players. Applicable frames also get estimated depth and masks. The saved RGB is used for the preview and export, with boxes and masks available on separate layers. [Frame annotation pipeline](game_edit/frame_annotations.py) · [Perception pipeline](game_edit/perception.py)
- **Review and export.** Model checks record evidence and unresolved candidates. The workbench lets a reviewer correct labels or decide whether a frame belongs in the dataset. Training preflight checks eligibility for the selected task. [Human review](game_edit/human_review.py) · [Training preflight](game_edit/training_export.py)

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

Relative depth and masks are model estimates. The package records which layers are available and which pixels are valid for training. Screens that consist entirely of menus or HUD are handled by the page policy. [Workflow diagram](docs/harness-data-workflow.en.svg) · [Annotation details](docs/multimodal-annotations.zh-CN.md)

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
```

Generated runs, real gameplay recordings, model weights and credentials live outside the repository. Tests that depend on optional research datasets skip when those fixtures are absent.
