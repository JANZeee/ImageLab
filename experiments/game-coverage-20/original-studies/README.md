# Original game scenes

English · [简体中文](README.zh-CN.md)

What happens when the game has no familiar HUD? We ran two text-only studies in ImageLab 0.15.0 on 15 December 2026. Nano Banana 3 drew one frame per prompt. Reference images, game memory and separate HUD rendering were off. Each output was 1344 × 756.

[Read all 14 prompts](prompts.md) · [Prompt catalog](prompts.json) · [Recorded results](../../../benchmarks/original-studies.json) · [36 digit checks](../../../benchmarks/original-spot-checks.csv)

## Impossible Controls

In *Sunfold*, a player peels a shadow off a wall to make a bridge. In *Weather Hem*, the player unpicks rain from a flooded valley and stitches it over dry soil. The eight stills explore how a single frame can show an action, its effect and the controls.

[![Eight original game concepts with their controls and an English description for each](../../../docs/images/impossible-controls.jpg)](../../../docs/images/impossible-controls-full.jpg)

| Game | Visual review | Annotation integrity | Archive readback |
| --- | --- | --- | --- |
| Sunfold | Passed | Review | Verified |
| Hush Glass | Failed | Passed | Verified |
| Weather Hem | Passed | Review | Verified |
| Breathshare | Passed | Review | Verified |
| The White Between | Passed | Failed | Blocked |
| Ringwinter | Passed | Review | Verified |
| Moiré Brood | Passed | Failed | Blocked |
| Undertide | Passed | Review | Verified |

The visual reviewer questioned the count of five bowls in *Hush Glass*. The leftmost bowl is already a spray of fragments, so the count is ambiguous. In *The White Between* and *Moiré Brood*, the segmentation model returned only background. ImageLab blocked both exports. Six archives could be reopened, but only one passed every annotation check. These stills test visual concepts and label handling. They do not establish that a mechanic is playable or unique.

## Six familiar formats

[View the six scenes](../../../docs/images/six-scenes.jpg) · [Compare frames, boxes, depth and segmentation](../../../docs/images/six-scenes-annotations.jpg)

| Game | OCR hits | Verified HUD hits | Target boxes | Initial depth and segmentation |
| --- | ---: | ---: | ---: | --- |
| Iron Meridian | 6/6 | 5/6 | 2 | Available |
| Echoes of Veyra | 6/6 | 3/6 | 1 | Available |
| Apex Velocity | 6/6 | 5/6 | 0 | Missing |
| Riftbound Dominion | 6/6 | 5/6 | 8 | Missing |
| The Last Biosphere | 3/6 | 5/6 | 0 | Available |
| Helix Frontiers | 6/6 | 6/6 | 0 | Available |
| **Total** | **33/36** | **29/36** | **11** | **4/6** |

The six prompts asked for 1920 × 1080. All frames kept the aspect ratio but fell short of that resolution. Five passed the first visual review. The sixth passed a second review of the same image after an object association error. All six archives opened, and all six still needed annotation review.

We picked six legible numeric values per image after generation. A hit requires the full value and a box covering the selected point with a three-pixel margin. Matching ignores whitespace and thousands separators and normalizes full-width colons. The two columns measure coverage at those points, with no penalty for unrelated false positives. For example, *Apex Velocity* shows 247 twice. The verified field on the steering wheel does not cover the point on the lower-right display.

**Diagnostic reruns.** Rows three and four in the annotation image show separately recomputed maps. Full-screen groups named `full_hud` and `game_world_main` had hidden every world pixel. Reclassifying those groups as `game_screen` restored the maps without changing the RGB images or child boxes. The racing mask had only one class and the MOBA mask covered just 15.6% of the frame. These reruns do not count as first-pass successes. All depth and class maps are model estimates.

## Check the records offline

Run from the repository root. The first command lists the prompts. The second reconstructs the recorded model inputs, verifies their hashes and recalculates the 36 checks from saved text and boxes. No API key is needed.

```sh
python experiments/game-coverage-20/original-studies/replay.py
python -m unittest discover -s tests -p test_original_studies.py
```

## Generate a new sample

Configure the workbench first. To match the drawing model, choose `gemini-nano-banana-3`. This command calls the configured providers and can incur charges. Use a new output directory.

```sh
uv run --locked python experiments/game-coverage-20/original-studies/replay.py --only 01-sunfold --live --output runs/sunfold
```

Replace `--only 01-sunfold` with `--suite six` or `--suite eight` to run a set. The replay runs generation, annotation and export in sequence. The original studies used background workers. Replay skips paired edits, independent digit audits and diagnostic retries. New renders may differ. Reassess coordinates on each new image. The repository includes contact sheets and selected evidence. Full training archives and local job histories stay outside Git.
