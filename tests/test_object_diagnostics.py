import unittest
from io import BytesIO

from PIL import Image, ImageDraw

from game_edit.catalog import digest
from game_edit.layout_render import _fit_sprite, render_layout
from game_edit.object_diagnostics import diagnose, repair_once


def png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def read(raw):
    with Image.open(BytesIO(raw)) as image:
        return image.copy()


class PersonDiagnosisTests(unittest.TestCase):
    def fixture(self, *, wide=False, keyed=False):
        base = Image.new("RGBA", (72, 68), (114, 121, 130, 255))
        material = Image.new("RGBA", (14, 30), (170, 0, 160, 0))
        draw = ImageDraw.Draw(material)
        draw.rectangle((2, 2, 11, 27), fill=(37, 77, 68, 255))
        if keyed:
            draw.rectangle((3, 2, 6, 2), fill=(189, 46, 169, 255))
        box = [16, 13, 36 if wide else 26, 39]
        obj = {"id": "p", "category": "people", "bbox_xyxy": box}
        background, sprite = png(base), png(material)
        scene, _ = render_layout(background, {"canvas_size": list(base.size), "objects": [obj]}, {"p": sprite})
        alpha = Image.new("L", base.size)
        alpha.paste(_fit_sprite(sprite, "p", (box[2]-box[0], 26)).getchannel("A"), tuple(box[:2]))
        return dict(background=background, sprite=sprite, scene=scene, alpha=png(alpha), target=obj,
                    label=dict(obj), label_image_sha256=digest(scene), matte_key="magenta")

    def test_correct_control_and_repaired_labels_do_not_redraw(self):
        args = self.fixture()
        scene, alpha, label, binding, report = repair_once(**args)
        self.assertEqual(report["before"]["classification"], "pass")
        self.assertEqual(report["action"], "no_change")
        self.assertEqual(report["steps_used"], 0)
        self.assertEqual(scene, args["scene"])
        wrong = {"id": "different", "category": "vehicle", "bbox_xyxy": [13, 13, 25, 39],
                 "attributes": {"speed": "not the courier's attribute"}, "confidence": 1.0}
        args.update(label=wrong, label_image_sha256="0"*64)
        scene, alpha, label, binding, report = repair_once(**args)
        self.assertEqual(report["before"]["classification"], "annotation_error")
        self.assertEqual(set(report["before"]["annotation_errors"]),
                         {"visible_bbox_mismatch", "object_id_mismatch", "category_mismatch", "image_binding_mismatch"})
        self.assertEqual(report["action"], "repair_annotation")
        self.assertEqual(report["after"]["classification"], "pass")
        self.assertEqual((scene, alpha, binding), (args["scene"], args["alpha"], digest(scene)))
        self.assertNotIn("attributes", label)
        self.assertNotIn("confidence", label)
        self.assertEqual(label["bbox_xyxy"], args["target"]["bbox_xyxy"])

    def test_mixed_case_conservatively_commits_one_label_action(self):
        args = self.fixture(wide=True, keyed=True)
        args["label"] = {**args["label"], "bbox_xyxy": [10, 10, 19, 19]}
        result = repair_once(**args)
        report = result[-1]
        self.assertEqual(report["before"]["classification"], "mixed_error")
        self.assertEqual(report["action"], "repair_annotation")
        self.assertEqual(report["steps_used"], 1)
        self.assertEqual(report["after"]["classification"], "visual_error")
        self.assertEqual(report["changed_pixels"], 0)
        self.assertEqual(result[0], args["scene"])

    def test_strict_repair_is_only_on_demonstrably_key_coloured_edges(self):
        args = self.fixture(wide=True, keyed=True)
        old_binding = args["label_image_sha256"]
        result, alpha, label, binding, receipt = repair_once(**args)
        self.assertEqual(receipt["action"], "decontaminate_matte")
        self.assertEqual(receipt["after"]["visual_errors"], ["aspect_distortion"])
        self.assertEqual(receipt["before"]["evidence"]["magenta_edge_pixels"], receipt["changed_pixels"])
        self.assertGreater(receipt["changed_pixels"], 0)
        self.assertEqual(receipt["after"]["evidence"]["magenta_edge_pixels"], 0)
        self.assertEqual(receipt["outside_object_changed_pixels"], 0)
        self.assertEqual(alpha, args["alpha"])
        self.assertEqual(label["bbox_xyxy"], args["target"]["bbox_xyxy"])
        self.assertNotEqual(binding, old_binding)
        self.assertEqual(binding, digest(result))
        args["matte_key"] = None
        result, _, _, _, receipt = repair_once(**args)
        self.assertEqual(receipt["action"], "defer")
        self.assertEqual(result, args["scene"])
        self.assertIn("unverified_matte_palette", receipt["after"]["manual_review"])

    def test_envelope_is_opt_in_and_preserves_lower_anchor_and_background(self):
        args = self.fixture(wide=True)
        _, _, _, _, hard = repair_once(**args)
        self.assertEqual(hard["action"], "defer")
        output, alpha, label, binding, loose = repair_once(**args, policy="envelope")
        self.assertEqual(loose["action"], "refit_at_anchor")
        self.assertEqual(loose["after"]["classification"], "pass")
        planned = args["target"]["bbox_xyxy"]
        self.assertEqual(loose["after"]["evidence"]["planned_bbox_xyxy"], planned)
        self.assertEqual(label["bbox_xyxy"], [21, 13, 31, 39])
        self.assertEqual(label["bbox_xyxy"], list(read(alpha).getbbox()))
        self.assertEqual(binding, digest(output))
        self.assertEqual(loose["outside_object_changed_pixels"], 0)
        self.assertEqual(loose["after"]["naturalness_status"], "not_measured")

    def test_coloured_clothing_extending_to_the_boundary_is_protected(self):
        args = self.fixture()
        material = read(args["sprite"])
        ImageDraw.Draw(material).rectangle((2, 2, 11, 27), fill=(180, 40, 165, 255))
        sprite = png(material)
        scene, _ = render_layout(args["background"], {"canvas_size": [72, 68], "objects": [args["target"]]},
                                 {"p": sprite})
        args.update(sprite=sprite, scene=scene, label_image_sha256=digest(scene))
        output, _, _, _, receipt = repair_once(**args)
        self.assertEqual(receipt["before"]["evidence"]["magenta_edge_pixels"], 0)
        self.assertEqual(receipt["action"], "no_change")
        self.assertEqual(output, scene)

    def test_reserved_spill_recovers_bound_edge_while_preserving_alpha_and_garments(self):
        args = self.fixture(keyed=True)
        mat = read(args["sprite"])
        pen = ImageDraw.Draw(mat)
        # This garment runs to the lower edge and into the opaque body. Its
        # genuine purple is distinguishable from a disjoint, keyed upper edge.
        pen.rectangle((2, 19, 11, 27), fill=(170, 52, 160, 255))
        sprite = png(mat)
        scene, _ = render_layout(args["background"], {"canvas_size": [72, 68], "objects": [args["target"]]}, {"p": sprite})
        args.update(scene=scene, sprite=sprite, label_image_sha256=digest(scene), matte_policy="reserved_spill")
        after, alpha, label, binding, report = repair_once(**args)
        self.assertEqual(report["action"], "recover_reserved_matte")
        before = report["before"]["evidence"]["matte_recovery"]
        fixed = report["after"]["evidence"]["matte_recovery"]
        self.assertGreater(before["displayed_magenta_band_pixels"], fixed["displayed_magenta_band_pixels"])
        self.assertGreater(fixed["displayed_magenta_band_pixels"], 0)
        self.assertEqual(fixed["pending_pixels"], 0)
        self.assertEqual(fixed["appearance_status"], "requires_visual_review")
        self.assertEqual(report["outside_object_changed_pixels"], 0)
        self.assertEqual(alpha, args["alpha"])
        self.assertEqual(read(after).crop((16, 30, 26, 39)).tobytes(), read(scene).crop((16, 30, 26, 39)).tobytes())
        self.assertEqual(repair_once(**{**args, "scene": after, "label": label, "label_image_sha256": binding})[-1]["action"],
                         "no_change")
        with self.assertRaisesRegex(ValueError, "品红"):
            repair_once(**{**args, "matte_key": None})
        altered = read(scene)
        altered.putpixel((17, 13), (252, 10, 229, 255))
        altered_png = png(altered)
        *_, refusal = repair_once(**{**args, "scene": altered_png, "label_image_sha256": digest(altered_png)})
        self.assertEqual(refusal["action"], "defer")
        self.assertIn("unbound_boundary_pixels", refusal["before"]["evidence_issues"])

    def test_protected_pixels_are_preserved_even_when_a_label_is_stale(self):
        args = self.fixture()
        edited = read(args["scene"])
        edited.putpixel((4, 4), (240, 25, 65, 255))
        args["scene"] = png(edited)
        output, _, _, _, receipt = repair_once(**args)
        self.assertEqual(receipt["before"]["classification"], "mixed_error")
        self.assertIn("protected_pixels_changed", receipt["before"]["visual_errors"])
        self.assertEqual(receipt["action"], "defer")
        self.assertEqual(output, args["scene"])

    def test_refit_does_not_erase_a_misplaced_layer_outside_the_frozen_region(self):
        args = self.fixture(wide=True)
        args["target"] = {**args["target"], "bbox_xyxy": [17, 13, 37, 39]}
        frame, _, _, _, receipt = repair_once(**args, policy="envelope")
        self.assertIn("outside_planned_envelope", receipt["before"]["visual_errors"])
        self.assertEqual(receipt["action"], "defer")
        self.assertEqual(frame, args["scene"])

    def test_inconsistent_or_absent_layer_evidence_defers(self):
        args = self.fixture()
        alpha = read(args["alpha"])
        alpha.putpixel((20, 17), 80)
        args["alpha"] = png(alpha)
        *_, report = repair_once(**args)
        self.assertEqual(report["action"], "defer")
        self.assertIn("layer_provenance_unverified", report["before"]["evidence_issues"])
        self.assertEqual(report["before"]["classification"], "needs_review")
        args["scene"] = args["background"]
        self.assertIn("object_not_visible", diagnose(**args)["evidence_issues"])
        args["alpha"] = png(Image.new("L", (2,2)))
        with self.assertRaises(ValueError):
            diagnose(**args)

    def test_missing_label_can_be_rebuilt_from_bound_visible_pixels(self):
        args = self.fixture()
        args.update(label=None, label_image_sha256=None)
        _, _, label, binding, report = repair_once(**args)
        self.assertEqual(label["category"], "people")
        self.assertEqual(binding, digest(args["scene"]))
        self.assertEqual(report["after"]["annotation_errors"], [])
