"""Read assistant-reviewed synthetic frames directly from a versioned dataset ZIP."""
import hashlib
import json
import re
from collections import Counter
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image


SCHEMA = "razerimagelab.training-release"
WORLD_FILES = {"depth": "depth.npy", "semantic": "semantic.png", "instances": "instances.png"}
SPLITS = ("train", "val", "test")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_array_sample(sample):
    """Validate a sample in the same representation consumed by a training loop."""
    rgb = sample["rgb"]
    height, width = rgb.shape[:2]
    if rgb.shape != (height, width, 3) or rgb.dtype != np.uint8:
        raise ValueError("Invalid RGB format")
    labels = sample["annotations"]
    if labels["image_size"] != [width, height] or labels["image_sha256"] != sample["image_sha256"]:
        raise ValueError("Labels do not describe this RGB frame")
    fields = labels["fields"]
    if not fields or not any(f["quality"]["primary"] is True for f in fields):
        raise ValueError("An accepted sample requires a primary, verified UI field")
    for f in fields:
        box = f["bbox_xyxy"]
        if (len(box) != 4 or not all(type(v) is int for v in box)
                or not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height)):
            raise ValueError("Text box is outside the final frame")
        if (f["status"] != "observed" or not f["raw_text"] or f.get("value") is None
                or f["raw_text"] != f["quality"]["second_read"]):
            raise ValueError("Field lacks matching visual readback")
    world = sample.get("world_valid")
    hud = sample["hud_mask"]
    if hud.dtype != np.bool_ or hud.shape != (height, width):
        raise ValueError("Invalid UI exclusion mask")
    if world is not None and (world.dtype != np.bool_ or world.shape != hud.shape
                              or not world.any() or np.any(world & hud)):
        raise ValueError("World and HUD visibility masks disagree")
    for kind in WORLD_FILES:
        data = sample.get(kind)
        policy = labels["modalities"][kind]
        if (labels.get("tier") == "supplemental" and policy["policy"] in ("scene","visible_world")
                and policy["status"] in ("insufficient_evidence","error","review_rejected","unverified")):
            if data is not None:
                raise ValueError(f"Excluded modality {kind} has training bytes")
            continue
        if policy["policy"] == "not_applicable":
            if data is not None or policy["status"] != "not_applicable":
                raise ValueError(f"Unexpected supervision for {kind}")
            continue
        if (policy["policy"] not in ("scene", "visible_world") or policy["status"] != "available"
                or world is None or data is None or data.shape != world.shape):
            raise ValueError(f"Missing applicable modality: {kind}")
        if kind == "depth":
            if data.dtype != np.float32 or not np.isfinite(data[world]).all() or not np.isnan(data[~world]).all():
                raise ValueError("Invalid floating-point relative depth or ignore pixels")
        else:
            if data.dtype != np.uint16 or data[~world].any():
                raise ValueError(f"Invalid {kind} class IDs or ignore pixels")
            ids = set(map(int, np.unique(data))) - {0}
            known = (set(map(int, labels["semantic_classes"])) if kind == "semantic"
                     else {r["instance_id"] for r in labels["instances"]})
            if ids != known:
                raise ValueError(f"Unresolved {kind} IDs")
    if "instances" in sample:
        for obj in labels["instances"]:
            yy, xx = np.nonzero(sample["instances"] == obj["instance_id"])
            bounds = [int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1]
            if obj["area"] != len(xx) or obj["bbox_xyxy"] != bounds:
                raise ValueError("Instance geometry is inconsistent with mask")
    if "supported_instances" in sample:
        expected = np.where(np.isin(sample["instances"], labels["supported_instance_ids"]), sample["instances"], 0)
        if not np.array_equal(sample["supported_instances"], expected):
            raise ValueError("Verified instance subset mismatch")
    layout = sample["ui_layout"]
    if (layout["image_sha256"] != sample["image_sha256"] or layout["coverage"] != "verified_subset"
            or layout["fields"] != fields):
        raise ValueError("UI layout differs from verified UI fields")


class TrainingDataset:
    """Indexable CPU dataset. Returns RGB (HWC), optional world arrays, masks and UI labels."""

    def __init__(self, archive, split=None):
        self.path = Path(archive)
        if split is not None and split not in SPLITS:
            raise ValueError("Unknown dataset split")
        with ZipFile(self.path) as z:
            self.manifest = json.loads(z.read("manifest.json"))
            if len(z.namelist()) != len(set(z.namelist())):
                raise ValueError("Duplicate ZIP entry")
        if self.manifest.get("schema") != SCHEMA or self.manifest.get("schema_version") != 1:
            raise ValueError("Unsupported training release")
        lineage_splits, rgb_seen, ids = {}, set(), set()
        for row in self.manifest["samples"]:
            if (row["split"] not in SPLITS or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", row["id"])
                    or row["id"] in ids or row["image_sha256"] in rgb_seen):
                raise ValueError("Invalid or duplicated training sample")
            if row.get("tier", "strict") != self.manifest.get("tier", "strict"):
                raise ValueError("Release tier mismatch")
            ids.add(row["id"])
            rgb_seen.add(row["image_sha256"])
            if not row["lineage"] or any(lineage_splits.setdefault(tag, row["split"]) != row["split"]
                                         for tag in row["lineage"]):
                raise ValueError("Missing lineage or train/evaluation split leakage")
        self.samples = [r for r in self.manifest["samples"] if split is None or r["split"] == split]

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        row = self.samples[index]
        with ZipFile(self.path) as z:
            def read(name):
                content = z.read("samples/" + row["id"] + "/" + name)
                if digest(content) != row["files"][name]:
                    raise ValueError(f"Checksum mismatch for {row['id']}/{name}")
                return content

            return decode_sample(row, read)


def decode_sample(row, read):
    def png(name, mask=False):
        with Image.open(BytesIO(read(name))) as im:
            data = np.array(im.convert("RGB") if name == "rgb.png" else im)
        if mask:
            if data.ndim != 2 or not np.isin(data, (0, 255)).all():
                raise ValueError("Invalid binary visibility mask")
            return data != 0
        return data

    if row["files"]["rgb.png"] != row["image_sha256"]:
        raise ValueError("Mismatched frame digest")
    sample = {"id": row["id"], "image_sha256": row["image_sha256"],
              "rgb": png("rgb.png"), "hud_mask": png("hud-mask.png", mask=True),
              "annotations": json.loads(read("annotations.json"))}
    if "world-valid.png" in row["files"]:
        sample["world_valid"] = png("world-valid.png", mask=True)
    for kind, name in WORLD_FILES.items():
        if name in row["files"]:
            sample[kind] = np.load(BytesIO(read(name)), allow_pickle=False) if kind == "depth" else png(name)
    if "supported-instances.png" in row["files"]:
        sample["supported_instances"] = png("supported-instances.png")
    sample["ui_layout"] = json.loads(read("ui-layout.json"))
    if sample["annotations"].get("tier","strict") != row.get("tier","strict"):
        raise ValueError("Annotation tier mismatch")
    verify_array_sample(sample)
    return sample


def verify(archive):
    dataset = TrainingDataset(archive)
    counts, splits, shapes, fields = Counter(), Counter(), {}, 0
    world_pixels, semantic_pixels, supported_pixels = 0, 0, 0
    for row, sample in zip(dataset.samples, dataset, strict=True):
        splits[row["split"]] += 1
        fields += len(sample["annotations"]["fields"])
        world_pixels += int(np.count_nonzero(sample.get("world_valid", [])))
        semantic_pixels += int(np.count_nonzero(sample.get("semantic", [])))
        supported_pixels += int(np.count_nonzero(sample.get("supported_instances", [])))
        for key in ("rgb", "hud_mask", "world_valid", "supported_instances", *WORLD_FILES):
            if key in sample:
                counts[key] += 1
                shapes[key] = {"shape": list(sample[key].shape), "dtype": str(sample[key].dtype)}
    return {"samples_read": len(dataset), "verified_fields_read": fields, "split_counts": dict(splits),
            "usable_world_pixels": world_pixels, "semantic_nonvoid_pixels": semantic_pixels,
            "supported_instance_pixels": supported_pixels, "arrays_read": dict(counts),
            "last_tensor_example": shapes, "lineage_disjoint": True}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    print(json.dumps(verify(parser.parse_args().archive), ensure_ascii=False, indent=2))
