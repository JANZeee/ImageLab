import base64
import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from game_edit.case_review import check_case, public_reviews
from game_edit.catalog import Catalog, default_dataset, digest
from game_edit.hud_review import measure_registered_health

REGISTRATION = {"track_xyxy": [10, 8, 110, 16], "support_xyxy": [8, 5, 112, 19]}
INTENT = "Set the selected health bar from 100% to 65%."


def frame(fill, *, noise=False, damage=False, color=235):
    image = Image.new("RGB", (120, 26), "#202830")
    if noise:
        for x in range(10, 110, 2):
            image.paste((color,) * 3, (x, 8, x + 1, 16))
    elif fill:
        image.paste((color,) * 3, (10, 8, 10 + fill, 16))
    if damage:
        image.putpixel((0, 23), (22, 28, 33))
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def upload(blob):
    return "data:image/png;base64," + base64.b64encode(blob).decode("ascii")


def visual(value, hud, scene="pass", *, unsplit=False, intent=None):
    worst = next(v for v in ("fail", "needs_review", "pass") if v in (value, hud))
    report = {
        "checks": {"intent_match": intent or worst, "scene_preserved": scene},
        "annotations": [],
        "reasons": ["Independent image observation."],
    }
    if not unsplit:
        report["hud_checks"] = {"fill_value": value, "hud_integrity": hud}
    return [{"type": "text", "text": json.dumps(report)}]


class RegisteredHudTests(unittest.TestCase):
    def test_measurement_is_bound_to_the_pair_and_independent_of_target(self):
        before, after = frame(100), frame(70)
        for target, verdict in [(65, "pass"), (64, "fail"), (95, "fail")]:
            evidence = measure_registered_health(
                before, after, INTENT.replace("65%", f"{target}%"), REGISTRATION
            )
            self.assertEqual(evidence["status"], verdict)
            self.assertEqual(
                (evidence["before_sha256"], evidence["after_sha256"]), (digest(before), digest(after))
            )
            self.assertEqual((evidence["previous_filled_pixels"], evidence["filled_pixels"]), (100, 70))
            self.assertTrue(evidence["outside_support_unchanged"])

    def test_unreadable_source_or_output_abstains_and_change_outside_support_fails(self):
        image = Image.open(BytesIO(frame(65)))
        image.paste("#202830", (10, 8, 15, 16))
        detached = BytesIO()
        image.save(detached, "PNG")
        cases = [
            (frame(65), frame(65), REGISTRATION, "unverified"),
            (frame(100), frame(65, color=160), REGISTRATION, "unverified"),
            (frame(100), frame(0), REGISTRATION, "unverified"),
            (frame(100), frame(0, noise=True), REGISTRATION, "unverified"),
            (frame(100), detached.getvalue(), REGISTRATION, "unverified"),
            (frame(100), frame(65, damage=True), REGISTRATION, "fail"),
            (frame(100), frame(65), {**REGISTRATION, "track_xyxy": [15, 8, 95, 16]}, "unverified"),
            (frame(100), frame(65), {**REGISTRATION, "support_xyxy": [0, 0, 120, 26]}, "unverified"),
        ]
        for before, after, registration, verdict in cases:
            with self.subTest(verdict=verdict, registration=registration):
                self.assertEqual(
                    measure_registered_health(before, after, INTENT, registration)["status"], verdict
                )

    def test_workbench_recheck_preserves_visual_judgment_and_replaces_only_numeric_errors(self):
        catalog = Catalog(default_dataset(), Path(self.enterContext(TemporaryDirectory())))
        model = self.enterContext(patch("game_edit.review.interact"))
        for value, integrity, scene, fill, damage, legacy, broad, expected in [
            ("fail", "pass", "pass", 65, False, False, None, "pass"),
            ("pass", "pass", "pass", 98, False, False, None, "fail"),
            ("fail", "fail", "pass", 65, False, False, None, "fail"),
            ("fail", "pass", "needs_review", 65, False, False, None, "needs_review"),
            ("pass", "pass", "pass", 65, True, False, None, "fail"),
            ("fail", "pass", "pass", 65, False, True, None, "fail"),
            ("pass", "pass", "pass", 65, False, False, "fail", "fail"),
            ("pass", "needs_review", "pass", 65, False, False, "pass", "needs_review"),
        ]:
            with self.subTest(value=value, integrity=integrity, fill=fill, expected=expected):
                model.return_value = visual(value, integrity, scene, unsplit=legacy, intent=broad)
                # Keep actual pair import/normalization, review and catalog persistence.
                case = catalog.import_pair(
                    {
                        "title": "Registered health",
                        "before": upload(frame(100)),
                        "after": upload(frame(fill, damage=damage)),
                        "instruction": INTENT,
                        "hud_registration": REGISTRATION,
                    }
                )
                record = check_case(catalog, case, "recheck")["semantic_recheck"]
                self.assertEqual(record["status"], expected)
                self.assertEqual(record["model_reasons"], ["Independent image observation."])
                self.assertEqual(record["focus"]["pixel_evidence"]["after_sha256"], case["after_sha256"])
                self.assertEqual(len(record["registered_views"]), 2)
                prompt = model.call_args.kwargs["parts"][0]["text"]
                self.assertNotIn("实测", prompt)
                self.assertNotIn("65/100", prompt)
                self.assertEqual(check_case(catalog, case, "recheck")["semantic_recheck"], record)
                if not legacy:
                    self.assertEqual(record["hud_checks"]["hud_integrity"], integrity)
        metadata = catalog.get(case["id"]).root / "case.json"
        changed = json.loads(metadata.read_bytes())
        changed["hud_registration"]["track_xyxy"][0] += 4
        metadata.write_text(json.dumps(changed), encoding="utf8")
        stale = public_reviews(catalog, catalog.get(case["id"]).public())
        self.assertFalse(stale["semantic_recheck"]["request_current"])
        self.assertEqual(model.call_count, 8)

    def test_vertical_edges_use_the_retained_prefix_and_signed_native_coordinates(self):
        def thick(fill, top, bottom):
            image = Image.new("RGB", (120, 26), "#202830")
            image.paste("white", (10, top, 10 + fill, bottom))
            buf = BytesIO()
            image.save(buf, "PNG")
            return buf.getvalue()

        registration = {"track_xyxy": [10, 10, 110, 16], "support_xyxy": [8, 4, 112, 22]}
        source = thick(100, 7, 18)
        for shift, verdict in [(0, "pass"), (-2, "pass"), (2, "pass"), (-3, "fail"), (3, "fail")]:
            with self.subTest(shift=shift):
                evidence = measure_registered_health(
                    source, thick(65, 7 + shift, 18 + shift), INTENT, registration
                )
                self.assertEqual(evidence["status"], "pass")
                edges = evidence["vertical_registration"]
                self.assertEqual(edges["status"], verdict)
                self.assertEqual(list(edges["offset_y_px"]), [shift, shift])
                self.assertEqual(edges["tolerance_px"], 2)
        # A very short prefix and a fill clipped by the top of both images each
        # prevent an independent two-edge check.
        tiny = measure_registered_health(source, thick(7, 7, 18), INTENT.replace("65%", "7%"), registration)
        self.assertEqual(tiny["vertical_registration"]["status"], "unverified")
        from game_edit.bar_pixels import _display
        from game_edit.hud_review import _vertical_registration

        source = _display(thick(100, 0, 18))
        cropped = _display(thick(65, 0, 18))
        edges = _vertical_registration(
            source, cropped, registration["track_xyxy"], registration["support_xyxy"], 65
        )
        self.assertEqual(edges["status"], "unverified")

    def test_policy_upgrade_reuses_only_an_identical_bound_visual_observation(self):
        from game_edit.case_review import HUD_REVIEW_VERSION

        catalog = Catalog(default_dataset(), Path(self.enterContext(TemporaryDirectory())))
        model = self.enterContext(patch("game_edit.review.interact", return_value=visual("pass", "pass")))
        case = catalog.import_pair(
            {
                "title": "Imported health",
                "before": upload(frame(100)),
                "after": upload(frame(65)),
                "instruction": INTENT,
                "hud_registration": REGISTRATION,
            }
        )
        initial = check_case(catalog, case, "recheck")["semantic_recheck"]
        path = catalog.runs / "semantic-reviews" / case["id"] / case["after_sha256"] / "recheck.json"
        prior = json.loads(path.read_bytes())
        prior["focus"]["pixel_evidence"].pop("vertical_registration")
        prior["review_strategy"] = HUD_REVIEW_VERSION
        binding = [
            HUD_REVIEW_VERSION,
            prior["model"],
            "recheck",
            case["id"],
            case["before_sha256"],
            case["after_sha256"],
            INTENT,
            prior["focus"],
        ]
        prior["review_request_sha256"] = digest(
            json.dumps(binding, ensure_ascii=False, sort_keys=True).encode()
        )
        path.write_text(json.dumps(prior), encoding="utf8")
        migrated = check_case(catalog, case, "recheck")["semantic_recheck"]
        self.assertEqual(migrated["registered_views"], initial["registered_views"])
        self.assertEqual(migrated["model_reasons"], prior["model_reasons"])
        self.assertEqual(prior, json.loads((path.parent / migrated["reused_visual_receipt"]).read_bytes()))
        self.assertEqual(model.call_count, 1)
        prior["review_request_sha256"] = "0" * 64
        path.write_text(json.dumps(prior), encoding="utf8")
        fresh = check_case(catalog, case, "recheck")["semantic_recheck"]
        self.assertNotIn("reused_visual_receipt", fresh)
        self.assertEqual(model.call_count, 2)


if __name__ == "__main__":
    unittest.main()
