"""Release the bundled examples incrementally. Only the supplied output directory is written."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_edit import split_registry, training_export as export, training_jobs
from game_edit.catalog import Catalog, digest
from game_edit.training_release import json_bytes


def run(catalog, folder):
    detection = {"purpose": "detection", "scope": "pack"}
    ids = [row["case_id"] for row in export.preflight(catalog, detection)["rows"] if row["eligible"]]
    assert len(ids) >= 4
    runs = [{"purpose": "detection", "case_ids": ids[:len(ids)//2]},
            detection, {"purpose": "edit_pairs", "scope": "pack"}]
    seen, stats = {}, []
    for n, selection in enumerate(runs, 1):
        report = export.preflight(catalog, selection)
        key = report["preflight_id"]
        training_jobs.submit(catalog, {**selection, "preflight_id": key})
        training_jobs._process(catalog, training_jobs._folder(catalog, key), threading.Event())
        job = training_jobs.status(catalog, key)
        assert job["state"] == "ready" and job["release"]["revision"] == n, job.get("error")
        manifest = split_registry.manifest(catalog, n)
        assert digest(json_bytes(manifest)) == job["release"]["manifest_sha256"]
        if folder:
            (folder / f"release-{n}.json").write_bytes(json_bytes(manifest))
        rows, labels, splits = {}, Counter(), {}
        for part in job["parts"]:
            number = part["number"]
            handle, length, name = training_jobs.download(catalog, key, number)
            with handle:
                raw = handle.read()
            assert len(raw) == length and digest(raw) == part["sha256"]
            labels.update(export.verify_archive(raw))
            with ZipFile(training_jobs._folder(catalog, key) / f"{number}.zip") as archive:
                volume = json.loads(archive.read("manifest.json"))
                assert volume["preflight_id"] == key and volume["volume_count"] == len(job["parts"])
                for sample in volume["samples"]:
                    cid = sample["case_id"]
                    assert cid not in rows and manifest["volume_by_case"][cid] == number
                    for tag in sample["lineage"]:
                        assert splits.setdefault(tag, sample["split"]) == sample["split"]
                    rows[cid] = sample
            if folder:
                (folder / name).write_bytes(raw)
        assert rows == {s["case_id"]: s for s in manifest["samples"]}
        stable = {cid for cid in rows if cid in seen}
        assert len(stable) == len(seen)
        for cid, row in rows.items():
            assert seen.setdefault(cid, row["split"]) == row["split"]
        stats.append({"revision": n, "purpose": selection["purpose"], "eligible": len(rows),
                      "excluded": report["excluded"], "reasons": dict(Counter(
                          reason for row in report["rows"] for reason in row["reasons"])),
                      "volumes": len(job["parts"]), "unchanged": len(stable), "counts": job["release"]["counts"],
                      "readback": dict(labels)})
    assert len(stats[-1]["counts"]) == 3 and stats[-1]["volumes"] > 1
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="New directory for the verified example ZIPs and manifests")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
    # Deliberately lower the asset limit for the small bundled examples.
    with tempfile.TemporaryDirectory() as path, patch.object(export, "MAX_EXPORT_BYTES", 256 * 1024):
        result = run(Catalog(ROOT / "datasets", Path(path) / "runs"), args.out)
    text = json.dumps({"test_volume_limit_kib": 256, "releases": result}, ensure_ascii=False, indent=2)
    if args.out:
        (args.out / "results.json").write_text(text, encoding="utf-8")
    print(text)
