# Fictional game generation and editing study

English · [简体中文](README.zh-CN.md)

The catalog defines 20 original game concepts. Each scenario has a frozen text prompt for generating one frame and a second prompt for editing a target UI field. The workflow records both frames, reviews the changed field, and validates the text, player and perception exports.

From the repository root, freeze the prompts without contacting a model.

```powershell
uv run --locked python experiments/game-coverage-20/run_batch.py --prompts-only --output runs/fictional-plan
```

Run generation and editing in a new directory after setting up the model configuration described on the [home page](../../README.md).

```powershell
uv run --locked python experiments/game-coverage-20/run_batch.py --output runs/fictional-coverage
uv run --locked python experiments/game-coverage-20/audit_annotations.py runs/fictional-coverage/dataset.zip runs/fictional-coverage/annotation-readback.json
```

The saved Nano Banana 2.1 and 3 runs each validated 40 exports across 20 pairs. The median of the paired mean absolute RGB difference outside the independently located widget was 3.2411 and 1.1226 respectively, on the 0–255 scale. Each model generated its own before image. Pixel differences reflect both edit preservation and differences in the starting images. [Saved comparison](../../benchmarks/fictional-game-coverage.json)

The aggregate records export checks. Frame-level annotation precision requires inspecting the source pixels and labels.
