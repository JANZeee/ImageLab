import unittest
from io import BytesIO
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from game_edit import cs2_feedback_pixels as pixels


class FeedbackPixelsTest(unittest.TestCase):
    def setUp(self):
        self.size = (240, 140)
        self.original = pixels._png(Image.new("RGB", self.size, "#232220"))
        self.red = pixels._png(Image.new("RGB", self.size, "#ff0000"))
        self.finding = {"action":"pixels", "kind":"duplicate_balance", "source_bbox":[30, 20, 54, 45],
                        "keep_bbox":[180, 120, 215, 136]}
        self.queue = {"action":"pixels", "kind":"misplaced_queue", "source_bbox":[75, 40, 115, 77],
                      "target_bbox":[173, 5, 216, 18]}

    def test_unmodified_guide_exterior_and_balance(self):
        with patch.object(pixels, "_draw", return_value=(self.red, {"response_model_version":"gemini-test"})) as draw:
            output, trace = pixels.repair_pixels(self.original, [self.finding, self.queue], model="gemini-test")
        self.assertEqual(draw.call_count, 1)
        result = np.asarray(Image.open(BytesIO(output)))
        before = np.asarray(Image.open(BytesIO(self.original)))
        mask = np.asarray(Image.open(BytesIO(draw.call_args.args[-1])))
        np.testing.assert_array_equal(before[mask == 0], result[mask == 0])
        np.testing.assert_array_equal(before[120:136, 180:215], result[120:136, 180:215])
        self.assertGreater(trace["changed_pixels"], 0)
        self.assertEqual(trace["outside_changed_pixels"], 0)
        self.assertEqual(trace["provider_model"], "gemini-test")

    def test_missing_or_ambiguous_mask_rejected_before_dispatch(self):
        examples = [{**self.finding, "keep_bbox":[43, 29, 64, 50]},
                    {**self.queue, "target_bbox":[-5, 15, 38, 60]},
                    {**self.queue, "target_bbox":[0, 0, 239, 135]},
                    {**self.queue, "target_bbox":None}]
        with patch.object(pixels, "_draw") as draw:
            for finding in examples:
                with self.subTest(finding=finding), self.assertRaises(ValueError):
                    pixels.repair_pixels(self.original, [finding], model="gemini-test")
            draw.assert_not_called()

    def test_labels_consume_no_drawing_budget(self):
        with patch.object(pixels, "_draw") as draw:
            output, trace = pixels.repair_pixels(self.original, [{"action":"label"}], model="gemini-test")
        self.assertIs(output, self.original)
        self.assertEqual(trace["drawing_calls"], 0)
        draw.assert_not_called()

    def test_native_dimensions_checked_and_alpha_retained(self):
        source_rgba = pixels._png(Image.new("RGBA", self.size, (2, 3, 4, 99)))
        larger = pixels._png(Image.new("RGB", (480, 280), "red"))
        with patch.object(pixels, "_draw", return_value=(larger, {})):
            candidate, trace = pixels.repair_pixels(source_rgba, [self.finding], model="gemini-test")
        with Image.open(BytesIO(candidate)) as result:
            self.assertEqual(result.size, self.size)
            self.assertEqual(result.getchannel("A").getextrema(), (99, 99))
        self.assertEqual(trace["native_size"], [480, 280])
        square = pixels._png(Image.new("RGB", (240, 240)))
        with patch.object(pixels, "_draw", return_value=(square, {})), self.assertRaises(ValueError):
            pixels.repair_pixels(self.original, [self.finding], model="gemini-test")

    def test_restores_witnessed_original_status_and_time_without_drawing(self):
        image=Image.new("RGB",(640,360),"#131315")
        candidate=pixels._png(Image.new("RGB",image.size,"#111111"))
        pen=ImageDraw.Draw(image)
        font=ImageFont.load_default(size=33)
        fields=[]
        for key,text,origin in [("queue_status","SEARCHING",(105,50)),("elapsed_time","00:42",(125,105))]:
            pen.text(origin,text,font=font,fill="white")
            fields.append({"status":"observed","key":key,"raw_text":text,"bbox_xyxy":list(pen.textbbox(origin,text,font=font))})
        source=pixels._png(image)
        sha=pixels.sha256(source).hexdigest()
        finding={"kind":"misplaced_queue","source_bbox":[30,10,315,210],"target_bbox":[405,30,632,84]}
        readings={"image_sha256":sha,"fields":fields}
        witness={"image_sha256":sha,"value":"00:42"}
        with patch.object(pixels,"_draw") as draw:
            restored,trace=pixels.restore_queue_text(source,candidate,finding,readings,witness)
            wrong,why=pixels.restore_queue_text(source,candidate,finding,readings,{**witness,"value":"00:24"})
            draw.assert_not_called()
        self.assertIsNone(wrong)
        self.assertFalse(why["applied"])
        self.assertTrue(trace["applied"])
        self.assertEqual(trace["drawing_calls"],0)
        changed=np.any(np.asarray(Image.open(BytesIO(restored)))!=np.asarray(Image.open(BytesIO(candidate))),axis=2)
        self.assertTrue(changed[30:84,405:632].any())
        changed[30:84,405:632]=False
        self.assertFalse(changed.any())


if __name__ == "__main__":
    unittest.main()
