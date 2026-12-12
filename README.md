# ImageLab (RAZERImageLab)

English · [简体中文](README.zh-CN.md)

ImageLab is a local workbench for editing game screenshots and preparing training data. Import a screenshot or start with a procedural example, then edit HUD values, add or remove objects, and compare the original and edited images. Review and export OCR, HUD values, player boxes, and optional model-derived depth and segmentation in YOLO, COCO, native JSON, or perception datasets, depending on the task.

## From image edit to training data

| Before | After |
| --- | --- |
| ![Procedural racing scene before editing](datasets/scenes/apex.png) | ![Same procedural racing scene with an orange car added](datasets/game-apex-01/after.png) |

This bundled example adds one vehicle on a procedurally drawn track. The catalog records the edit instruction, expected object box, and allowed edit region. [Example catalog](datasets/pairs.json) · [Edit-region mask](datasets/game-apex-01/allowed.png)

```mermaid
flowchart LR
    A["Import a screenshot or generate a scene"] --> B["Edit a HUD field or scene object"]
    B --> C["Review original, edit and labels together"]
    C --> D["Select exports for training or evaluation"]
    D --> E["YOLO, COCO, JSON or perception dataset"]
```

| Workflow | What the workbench records |
| --- | --- |
| Versioned edits | Source and edited images, edit instructions, and task-level review |
| Annotation review | OCR text, HUD fields, player boxes, and eligible model-derived depth and masks |
| Dataset export | Format-specific assets and metadata for downstream training |

[Detailed workflow diagram](docs/harness-data-workflow.en.svg) · [Annotation schema](docs/multimodal-annotations.zh-CN.md)

## Fictional game benchmark

Both recorded runs validated **40 exported frames across 20 before-and-after pairs** using the same frozen prompts. The median background change below is the median across pairs of mean absolute RGB differences outside the independently located target widget, on a 0–255 scale.

| Metric | Nano Banana 2.1 | Nano Banana 3 |
| --- | ---: | ---: |
| Validated exported frames | 40 | 40 |
| Target localized automatically | 39/40 | 40/40 |
| Verified HUD fields | 120 | 170 |
| Median RGB difference outside target widget | 3.2411 | 1.1226 |

Each model generated its own source images, so the pixel differences reflect both edit preservation and variation in starting images. The export audit measures file and label consistency. [Study and commands](experiments/game-coverage-20/README.md) · [Aggregate results](benchmarks/fictional-game-coverage.json)

## Quick start

Run from the repository root with Python 3.11+ and uv.

```powershell
uv sync --locked
uv run --locked RAZERImageLab --runs-dir ./runs
```

Open the local address printed in the terminal. The repository includes 14 original procedurally drawn before-and-after examples for offline review. Cloud model features require credentials configured locally in **API & Model Settings**.

## Project layout

| Path | Contents |
| --- | --- |
| `game_edit/` | Local server, editing workflows, annotation, evaluation and export |
| `frontend/` | Workbench controls and language resources |
| `datasets/` | Procedural examples with an image and mask manifest |
| `benchmarks/` | Historical summaries with their original evaluation scope |
| `tests/` | Application and research tests |
| `docs/` | Workflow diagram and annotation reference |

Generated runs, real gameplay recordings, research datasets, model weights and credentials are kept in the originating environments. Tests that exercise optional datasets or experiment artifacts require the corresponding source fixtures.

Run the development checks from the repository root. The Python suite skips fixture-dependent tests when optional research data is unavailable.

```powershell
uv run --locked python -m unittest discover -s tests
node --test tests/frontend/*.test.cjs
uv run --locked python scripts/build_ui.py --check
```

[Workflow diagram](docs/harness-data-workflow.en.svg) · [Annotation schema (Chinese)](docs/multimodal-annotations.zh-CN.md)

[20-scenario fictional game study, prompt setup and export checks](experiments/game-coverage-20/README.md)
