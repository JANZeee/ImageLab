"""No calls to a model, scheduled jobs or access to a user's data pack."""
import base64
from io import BytesIO
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from game_edit import batch_inputs as batch
from game_edit import page_plan, people_plan


def upload(filename, raw):
    data = raw.encode("utf8") if isinstance(raw, str) else raw
    return {"filename": filename, "content_base64": base64.b64encode(data).decode()}


def workbook(*, row=None, shared=None, extra="", target="worksheets/sheet2.xml", sheets="", row_attrs=""):
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    if shared is None:
        shared = f'<sst {ns}><si><t>prompt</t></si><si><r><t>A </t></r><r><t>race</t></r></si></sst>'
    if row is None:
        row = '<c r="A2" t="s"><v>1</v></c><c r="C2" t="inlineStr"><is><t>移除石头</t></is></c>'
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as book:
        book.writestr("xl/workbook.xml", f'<workbook {ns} {rel}><sheets><sheet name="Jobs" r:id="rId1"/>'
                                         f'{sheets}</sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels",
                      f'<Relationships><Relationship Id="rId1" Target="{target}"/></Relationships>')
        book.writestr("xl/sharedStrings.xml", shared)
        book.writestr("xl/worksheets/sheet2.xml", f'<worksheet {ns}><sheetData><row r="1">'
                       '<c r="A1" t="s"><v>0</v></c><c r="B1" t="str"><v>title</v></c>'
                       '<c r="C1" t="inlineStr"><is><t>edit_1</t></is></c></row>'
                       f'<row r="2" {row_attrs}>{row}</row></sheetData></worksheet>')
        if extra:
            book.writestr("xl/styles.xml", extra)
    return upload("test.XLSX", stream.getvalue())


class BatchInputTests(unittest.TestCase):
    def test_deterministic_variants_preserve_page_headcount_and_numbers(self):
        for text in ("赛车比赛中可见 3 个玩家，时速 143，5 圈，名次 2/8。", "Two players in gameplay. Score 16:9. No HUD."):
            request = {"prompt": text, "count": 100, "edits": ["保持原来的镜头", "移除路牌"]}
            rows = batch.parse(request)
            self.assertEqual(rows[0]["prompt"], text)
            self.assertEqual(len({row["prompt"] for row in rows}), 100)
            self.assertEqual(rows, batch.parse(request))
            self.assertEqual(rows, batch.parse({"items": rows}))
            for row in rows:
                self.assertTrue(row["prompt"].startswith(text))
                self.assertFalse(re.search(r"\d", row["prompt"][len(text):]))
                self.assertEqual(page_plan.classify_page(row["prompt"]), page_plan.classify_page(text))
                self.assertEqual(people_plan._intent(row["prompt"]), people_plan._intent(text))
                self.assertEqual(row["edits"], request["edits"])
            rows[1]["edits"].clear()
            self.assertEqual(len(rows[0]["edits"]), 2)
            self.assertEqual(len(request["edits"]), 2)

    def test_interface_and_exact_brief(self):
        self.assertEqual(batch.parse({"prompt": "  plain  ", "count": 1}),
                         [{"title": "", "case_id": "", "prompt": "plain", "edits": []}])
        for brief, word in (("游戏设置页，音效为 ON", "背景"), ("Results screen, score 20", "background")):
            self.assertIn(word, batch.parse({"prompt": brief, "count": 2})[1]["prompt"])

    def test_known_image_and_generation(self):
        data = [{"case_id": "a-1_2", "title": " 修改 ", "edits": ["A", "B"]},
                {"prompt": "比赛中", "edit_1": "变为阴天"}]
        self.assertEqual(batch.parse({"items": data}), [
            {"title": "修改", "prompt": "", "case_id": "a-1_2", "edits": ["A", "B"]},
            {"title": "", "prompt": "比赛中", "case_id": "", "edits": ["变为阴天"]}])

    def test_lengths_and_ambiguous_input(self):
        maximum = {"title": "a" * 80, "prompt": "b" * 8000, "edits": ["c" * 2000] * 2}
        self.assertEqual(batch.parse({"items": [maximum]})[0]["title"], maximum["title"])
        for row in [None, {}, {"prompt": 10}, {"title": 10, "prompt": "x"},
                    {"case_id": "q"}, {"case_id": "../z", "edits": ["x"]},
                    {"prompt": "x", "case_id": "a"}, {"prompt": "x", "other": ""},
                    {"prompt": "x", "edit_2": "B"}, {"prompt": "x", "edits": [], "edit_1": ""},
                    {"prompt": "x", "edits": "not a list"}, {"prompt": "x", "edits": [""]},
                    {"prompt": "x", "edits": ["1", "2", "3"]}, {"prompt": "x", "edits": [1]},
                    {"prompt": "\udc11"}, {"prompt": "x\0"}, {"prompt": "x" * 8001},
                    {"title": "x" * 81, "prompt": "a"}, {"prompt": "a", "edits": ["b" * 2001]}]:
            with self.subTest(fields=list(row or {})), self.assertRaisesRegex(ValueError, "第 2 行"):
                batch.parse({"items": [{"prompt": "ok"}, row]})
        with self.assertRaisesRegex(ValueError, "8000"):
            batch.parse({"prompt": "b" * 8000, "count": 2})

    def test_no_coercion_or_unbounded_batches(self):
        for payload in [None, [], {}, {"prompt": "a"}, {"items": []}, {"items": "x"},
                        {"items": [{"prompt": "a"}] * 101}, {"prompt": "a", "count": 1, "items": []},
                        *({"prompt": "a", "count": n} for n in (0, -1, 101, 1.0, "1", True))]:
            with self.subTest(kind=type(payload)), self.assertRaises(ValueError):
                batch.parse(payload)

    def test_csv_unicode_bom_and_quoted_newlines(self):
        doc = '\ufeffprompt,title,case_id,edit_1,edit_2\r\n"Left, right\nnow",示例\r\n\r\n,,case_2,夜景,晴天\r\n'
        rows = batch.parse(upload("清单.csv", doc))
        self.assertEqual(rows[0]["prompt"], "Left, right\nnow")
        self.assertEqual(rows[1]["edits"], ["夜景", "晴天"])
        self.assertEqual(rows[1]["case_id"], "case_2")

    def test_table_rejects_bad_headings_or_excess_rows(self):
        for doc in ["prompt,prompt\nA,B", "Prompt,PROMPT\nA,B", "prompt,cost\nA,B",
                    "prompt\nA,B", "random\nA", "prompt\n", "prompt\n\"bad", "prompt\n" + "ok\n" * 101]:
            with self.subTest(doc=doc[:20]), self.assertRaises(ValueError):
                batch.parse(upload("x.csv", doc))

    def test_json_accepts_both_shapes_without_implicit_coercion(self):
        rows = [{"title": "首页", "prompt": "主菜单"}, {"case_id": "xyz", "edits": ["添加车辆"]}]
        for data in (rows, {"items": rows}):
            self.assertEqual(batch.parse(upload("file.json", json.dumps(data))), batch.parse({"items": rows}))
        for text in ('[{"prompt":"a","prompt":"b"}]', '{"items":[],"extra":true}', '{}', '[]', '[' * 2000):
            with self.assertRaises(ValueError):
                batch.parse(upload("x.JSON", text))

    def test_upload_is_bounded_and_never_opens_a_path(self):
        with patch("builtins.open", side_effect=AssertionError("unexpected disk read")):
            for data in [upload("../x.csv", "prompt\nhi"), upload("x.xlsm", "prompt\nhi"), upload("x.json", b"\xff"),
                         upload("x.csv", b""), upload("y.csv", b"x" * (batch.MAX_FILE_BYTES + 1)),
                         {"filename": "x.json", "content_base64": "====!!"}]:
                with self.assertRaises(ValueError):
                    batch.parse(data)

    def test_sparse_excel_shared_and_inline_rich_text(self):
        for target in ("worksheets/sheet2.xml", "/xl/worksheets/sheet2.xml"):
            self.assertEqual(batch.parse(workbook(target=target)),
                             [{"title": "", "case_id": "", "prompt": "A race", "edits": ["移除石头"]}])

    def test_excel_invalid_formats(self):
        for data in [upload("demo.xlsx", "not a workbook"),
                     workbook(row='<c r="A2" t="str"><f>SUM(1,2)</f><v>3</v></c>'),
                     workbook(row='<c r="A2" t="s"><v>-1</v></c>'),
                     workbook(row='<c r="B5" t="str"><v>x</v></c>'),
                     workbook(row='<c r="XFD2" t="n"><v>1</v></c>'),
                     workbook(row_attrs='hidden="1"'), workbook(sheets='<sheet name="Other" r:id="rId2"/>'),
                     workbook(target="https://example.com/sheet.xml"), workbook(target="../sheet.xml"),
                     workbook(extra="a" * (4 * 1024**2 + 1)),
                     workbook(shared='<sst>' + '<si/>' * 50_001 + '</sst>'),
                     workbook(shared='<sst><si><t>prompt</t></si><si><t>' + ' ' * 8001 + '</t></si></sst>'),
                     workbook(shared='<!DOCTYPE sst [<!ENTITY p "prompt">]><sst><si><t>&p;</t></si></sst>')]:
            with self.assertRaises(ValueError):
                batch.parse(data)

    def test_distributed_csv_sample(self):
        csv = Path(__file__).resolve().parents[1] / "docs/examples/image-batch.csv"
        rows = batch.parse(upload(csv.name, csv.read_bytes()))
        self.assertGreaterEqual(len(rows), 2)
        self.assertTrue(all(r["prompt"] for r in rows))
