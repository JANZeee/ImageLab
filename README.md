# ImageLab (RAZERImageLab)

English · [简体中文](README.zh-CN.md)

ImageLab is a local workbench for editing game screenshots and preparing training data. Import a screenshot or start with a procedural example, then edit HUD values, add or remove objects, and compare the original and edited images. Review and export OCR, HUD values, player boxes, and optional model-derived depth and segmentation in YOLO, COCO, native JSON, or perception datasets, depending on the task.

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
