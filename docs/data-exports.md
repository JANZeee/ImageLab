# ImageLab exports

[English README](../README.md) · [简体中文 README](../README.zh-CN.md) · [感知与标注说明](multimodal-annotations.zh-CN.md)

## Download the selected image and labels

Open **Labels → Automatic annotations → Download image and annotations**. This archive binds the results to one saved frame.

| File | Meaning |
| --- | --- |
| `image.png` | Selected RGB frame at its original resolution |
| `manifest.json` | Versions, case ID, SHA-256, image dimensions, completion state and available outputs |
| `ocr.json` | Confirmed words, unresolved readings, HUD fields and verification evidence |
| `players.json` | Player and other candidates, their boxes and the coverage review |
| `yolo/classes.txt` and `yolo/labels/image.txt` | Optional single-class player labels with normalized center x, center y, width and height |
| `perception.zip` | Optional nested archive of model-derived depth and segmentation |

JSON boxes use absolute `[left, top, right, bottom]` pixels. Right and bottom are exclusive. An omitted YOLO file means the frame did not meet the player coverage criteria. An eligible frame with no player has an empty label file.

## Use depth and segmentation

The perception archive includes `rgb.png` and a manifest. Available `depth.npy` arrays store float32 relative depth, with larger values nearer the camera. Invalid positions are NaN. `semantic.png` and `instances.png` are lossless ID images. Class 0 denotes unknown, and instance 0 covers non-instance or unknown pixels. Read the validity masks and modality status before using values for training. Color previews are for inspection.

## Build a reviewed or training dataset

- **Human review export** packages accepted annotations as YOLO, COCO or native JSON. Scope can be one case or one pack.
- **Training export** preflights samples for detection, HUD OCR, depth, segmentation or paired edits. The exported manifest records lineage and split membership. Read the preflight report before treating an omitted sample as a negative.

[Frame archive implementation](../game_edit/frame_annotations.py) · [Perception schema](multimodal-annotations.zh-CN.md) · [Training package validation](../game_edit/training_export.py)
