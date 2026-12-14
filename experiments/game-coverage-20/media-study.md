# Image and video smoke tests

Create a prompt plan for ten existing games, ten fictional games and three short video scenarios. This command makes no model calls.

```powershell
uv run --locked python experiments/game-coverage-20/run_media_study.py runs/media-check --mode plan
```

The following commands use the configured providers and may incur charges. Start small with an individual case. Omit `--only` to run every scenario of that type.

```powershell
uv run --locked python experiments/game-coverage-20/run_media_study.py runs/media-check --mode images --only fh5
uv run --locked python experiments/game-coverage-20/run_media_study.py runs/media-check --mode videos --only v-coast
uv run --locked python experiments/game-coverage-20/run_media_study.py runs/media-check --mode frames --only v-coast
```

The video step saves the clip without starting per-frame analysis. The frame step samples the first, middle and last frame and sends the middle frame through the image workflow. To inspect a full run offline, use `inspect_multimedia.py runs/media-check --output runs/media-check/quality.json`. The report flags missing scenarios after a partial run. A valid archive shows that pixels and labels can be read back. Judge their quality separately.
