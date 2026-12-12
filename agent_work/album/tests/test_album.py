"""Regression tests. No credentials, local repositories or live API calls required."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from grid import as_cell, unpack, verify
from sheets import GoogleSheets, prepare, push
from tables import HEADERS, from_rows, to_rows
from validate import check, loads, read, require_valid


def example(name="complete"):
    return read(ROOT / "examples" / (name + ".json"))


def table_rows(snapshot, tab):
    return next(s for s in snapshot["sheets"] if s["properties"]["title"] == tab)["data"][0]["rowData"]


def cells(row):
    return {"values": [as_cell(x) for x in row]}


def snapshot(doc=None):
    tables = to_rows(doc) if doc else {}
    snap = {"spreadsheetId": "test", "sheets": []}
    for i, (name, header) in enumerate(HEADERS.items()):
        rows = tables.get(name, [header])
        snap["sheets"].append({
            "properties": {"sheetId": 17 * i, "title": name, "gridProperties": {"rowCount": 1000}},
            "data": [{"rowData": [cells(row) for row in rows]}]})
    return snap


class FakeSheets:
    """Apply the actual emitted updateCells masks to a copy of a spreadsheet."""
    def __init__(self, state):
        self.state = deepcopy(state)
        self.writes = []

    def snapshot(self):
        return deepcopy(self.state)

    def write(self, requests):
        if requests:
            self.writes.append(deepcopy(requests))
        for req in requests:
            u = req["updateCells"]
            assert u["fields"] == "userEnteredValue" and len(u["rows"]) == 1
            r = u["range"]
            s = next(s for s in self.state["sheets"] if s["properties"]["sheetId"] == r["sheetId"])
            rows = s["data"][0]["rowData"]
            assert r["endRowIndex"] == r["startRowIndex"] + 1
            while len(rows) < r["endRowIndex"]:
                rows.append({"values": []})
            row = rows[r["startRowIndex"]].setdefault("values", [])
            while len(row) < r["endColumnIndex"]:
                row.append({})
            values = u["rows"][0]["values"]
            assert len(values) == r["endColumnIndex"] - r["startColumnIndex"]
            row[r["startColumnIndex"]:r["endColumnIndex"]] = deepcopy(values)


class Validate(unittest.TestCase):
    def setUp(self):
        self.doc = example()
        self.track = self.doc["tracks"][0]

    def rejects(self, fragment):
        self.assertIn(fragment, "\n".join(check(self.doc)[0]))

    def test_example_roundtrips(self):
        for name in ("partial", "complete", "variants"):
            with self.subTest(name=name):
                d = example(name)
                require_valid(d, strict=True)
                self.assertEqual(from_rows(to_rows(d), d["album_id"]), d)
                for src in d["sources"]:
                    self.assertIn(src["locator"], (ROOT/src["ref"]).read_text(encoding="utf8"))

    def test_duplicate_json_keys(self):
        with self.assertRaises(ValueError):
            loads('{"state":"Working","state":"Ready"}')

    def test_missing_required_key(self):
        del self.track["work_year"]
        self.rejects("work_year")

    def test_unsearched_ready(self):
        self.track["gaps"][0]["status"] = "Unsearched"
        self.rejects("status")

    def test_ref_in_each_section(self):
        self.doc["album"]["links"] = [{"label":"sample","url":"https://example.org","refs":["X"]}]
        self.track["notes"] = [{"text":"memo","refs":["Y"]}]
        self.track["basis"][0]["refs"] = ["Z"]
        self.track["gaps"][0]["refs"] = ["W"]
        self.assertEqual(len(check(self.doc)[0]), 4)

    def test_duplicate_source(self):
        self.doc["sources"].append(deepcopy(self.doc["sources"][0]))
        self.rejects("重複")

    def test_duplicate_position(self):
        self.doc["tracks"].append(deepcopy(self.track))
        self.rejects("position 1 が重複")

    def test_missing_field_assignment(self):
        self.track["basis"][0]["fields"].remove("number")
        self.rejects(".number")

    def test_double_assignment(self):
        self.track["basis"][1]["fields"].append("number")
        self.rejects("重複")

    def test_null_with_basis_and_value_with_gap(self):
        self.track.update(number=None, version="Remastering")
        self.rejects(".number は gaps")
        self.rejects(".version は basis")

    def test_real_dates(self):
        event = self.doc["album"]["dates"][0]
        for value in ("2024", "2024-02", "2024-02-29"):
            event["date"] = value
            require_valid(self.doc)
        event["date"] = "2025-02-29"
        self.rejects("実在しない日付")

    def test_disc_total_mismatch(self):
        self.doc["album"]["track_counts"] = {"total": 1, "by_disc": [2]}
        self.rejects("合計")

    def test_track_count_mismatch(self):
        self.doc["album"]["track_counts"] = {"total": 2, "by_disc": []}
        self.rejects("全2曲")

    def test_disc_count_only(self):
        self.doc["album"]["track_counts"] = {"total": None, "by_disc": [1, 1]}
        self.rejects("実数")

    def test_ready_requires_contiguous_positions(self):
        self.track["position"] = 2
        self.rejects("欠落")

    def test_partial_extraction_is_resumable(self):
        d = example("partial")
        d["tracks"].pop()
        self.assertTrue(require_valid(d))
        with self.assertRaises(ValueError):
            require_valid(d, strict=True)

    def test_soundtrack_duration(self):
        d = example("partial")
        d["tracks"][0]["duration"] = "1:64:02"
        with self.assertRaisesRegex(ValueError, "duration"):
            require_valid(d)
        del d["tracks"][0]["duration"]
        with self.assertRaisesRegex(ValueError, "duration"):
            require_valid(d)

    def test_optional_duration_explicit_null(self):
        self.track["duration"] = None
        self.track["gaps"][0]["fields"].append("duration")
        self.assertEqual(from_rows(to_rows(self.doc), "DEMO-1"), self.doc)

    def test_not_found_requires_two_attempts(self):
        self.track["gaps"][0].update(status="NotFound", attempts=["one"])
        self.rejects("attempts")

    def test_issue_11_shape(self):
        d = example("variants")
        for i, name in [(1, "旧譜 収録曲"), (2, "星庭楽団 提供曲"), (3, "本盤 書き下ろし曲")]:
            t = d["tracks"][i]
            t["version"] = name
            if i > 1:
                t["work"] = t["vocals"][0] if i == 2 else d["album"]["title"]
            for g in t["gaps"]:
                g["fields"] = [k for k in g["fields"] if t[k] is None]
        errors, warnings = check(d)
        self.assertEqual((len(errors), len(warnings)), (5, 5))

    def test_role_warnings_block_ready_plan(self):
        d = example("variants")
        d["tracks"][0]["version"] = "原盤 収録曲"
        self.assertTrue(require_valid(d))
        with self.assertRaisesRegex(ValueError, "用途"):
            prepare(snapshot(), d)


class Sheets(unittest.TestCase):
    def setUp(self):
        self.doc = example("variants")
        self.doc["album_id"] = "A001"
        self.snap = snapshot(example("partial"))
        self.job = ["J", "A001", "Research", "all", "Running", 1, "issue", None, "人のメモ"]
        table_rows(self.snap, "Jobs").append(cells(self.job))

    def test_http_shape(self):
        with patch.dict("os.environ", GOOGLE_SHEETS_ACCESS_TOKEN="fake"):
            api = GoogleSheets("test")
        with patch.object(api, "request", return_value=self.snap) as req:
            api.snapshot()
            self.assertIn("userEnteredValue", req.call_args.args[0])
            self.assertEqual(req.call_args.args[0].count("ranges="), 4)
            api.write([{"test": 1}])
            self.assertEqual(req.call_args.args, (":batchUpdate", b'{"requests":[{"test":1}]}'))

    def test_preserve_other_album_and_finish_after_readback(self):
        api = FakeSheets(self.snap)
        before, _ = unpack(self.snap)
        plan = prepare(self.snap, self.doc, job_id="J")
        push(api, self.doc, plan["apply_token"], job_id="J")
        after, _ = unpack(api.state)
        self.assertEqual(len(api.writes), 2)
        self.assertEqual(after["Jobs"][1][4], "Done")
        self.assertEqual(after["Jobs"][1][-1], "人のメモ")
        self.assertEqual(after["Jobs"][1][5], 1)
        self.assertEqual(from_rows(after, "DEMO-2"), from_rows(before, "DEMO-2"))
        self.assertEqual(from_rows(after, "A001"), self.doc)
        self.assertEqual(prepare(api.state, self.doc)["requests"], [])

    def test_readback_failure_keeps_job_running(self):
        api = FakeSheets(self.snap)
        plan = prepare(self.snap, self.doc, job_id="J")
        with patch.object(api, "write") as ignore_write:
            with self.assertRaises(ValueError):
                push(api, self.doc, plan["apply_token"], job_id="J")
            self.assertEqual(ignore_write.call_count, 1)

    def test_stale_snapshot(self):
        plan = prepare(self.snap, self.doc)
        table_rows(self.snap, "Jobs")[1]["values"][-1] = as_cell("人の変更")
        api = FakeSheets(self.snap)
        with self.assertRaisesRegex(ValueError, "変わりました"):
            push(api, self.doc, plan["apply_token"])
        self.assertEqual(api.writes, [])

    def test_job_state_not_album_state(self):
        table_rows(self.snap, "Jobs")[1]["values"][4] = as_cell("Working")
        with self.assertRaisesRegex(ValueError, "status"):
            prepare(self.snap, self.doc, job_id="J")

    def test_demo_cannot_be_sent(self):
        with self.assertRaisesRegex(ValueError, "練習用"):
            push(FakeSheets(self.snap), example(), "token")

    def test_formula_like_strings_and_types(self):
        self.doc["tracks"][0]["title"] = '=IMPORTXML("example","a")'
        api = FakeSheets(self.snap)
        api.write(prepare(api.state, self.doc)["requests"])
        row = table_rows(api.state, "Tracks")[3]["values"]
        self.assertEqual(row[4]["userEnteredValue"], {"stringValue": self.doc["tracks"][0]["title"]})
        self.assertEqual(row[3]["userEnteredValue"], {"stringValue":"01"})
        self.assertEqual(row[1]["userEnteredValue"], {"numberValue":1})
        verify(unpack(api.state)[0], self.doc)

    def test_existing_formula_protected(self):
        table_rows(self.snap, "Tracks")[1]["values"][4] = {"userEnteredValue":{"formulaValue":"=1"}}
        with self.assertRaisesRegex(ValueError, "数式"):
            prepare(self.snap, self.doc)

    def test_invalid_arrays_and_stringified_numbers(self):
        for col, value in [(6, "['voice']"), (1, "1"), (3, 1)]:
            tables = to_rows(self.doc)
            tables["Tracks"][1][col] = value
            with self.assertRaises(ValueError):
                from_rows(tables, "A001")

    def test_reordered_headers_rows_and_gaps(self):
        snap = snapshot(self.doc)
        rows = table_rows(snap, "Tracks")
        for r in rows:
            r["values"].reverse()
        rows[1], rows[2] = rows[2], rows[1]
        rows.insert(2, {})
        self.assertEqual(prepare(snap, self.doc)["requests"], [])
        rows[0]["values"][0] = as_cell("wrong")
        with self.assertRaisesRegex(ValueError, "ヘッダー"):
            prepare(snap, self.doc)

    def test_no_implicit_row_deletion(self):
        snap = snapshot(self.doc)
        self.doc["tracks"].pop()
        self.doc["album"]["track_counts"].update(total=9, by_disc=[5,4])
        with self.assertRaisesRegex(ValueError, "既存行"):
            prepare(snap, self.doc, allow_clear=True)

    def test_null_requires_opt_in(self):
        snap = snapshot(self.doc)
        table_rows(snap, "Tracks")[2]["values"][5] = as_cell("収録曲")
        with self.assertRaisesRegex(ValueError, "Tracks!F3"):
            prepare(snap, self.doc)
        plan = prepare(snap, self.doc, allow_clear=True)
        self.assertEqual(plan["clears"], ["Tracks!F3"])
        api = FakeSheets(snap)
        push(api, self.doc, plan["apply_token"], allow_clear=True)
        verify(unpack(api.state)[0], self.doc)

    def test_no_source_reuse(self):
        snap = snapshot(self.doc)
        self.doc["sources"][0]["ref"] = "other.md"
        with self.assertRaisesRegex(ValueError, "別資料"):
            prepare(snap, self.doc)

    def test_duplicate_source_key_in_sheet(self):
        snap = snapshot(self.doc)
        rows = table_rows(snap, "Evidence")
        rows.append(rows[1])
        with self.assertRaisesRegex(ValueError, "重複"):
            prepare(snap, self.doc)

    def test_nested_whitespace_is_not_an_edit(self):
        snap = snapshot(self.doc)
        table_rows(snap, "Albums")[1]["values"][7] = as_cell('[ "CD" ]')
        self.assertEqual(prepare(snap, self.doc)["requests"], [])

    def test_overwrite_is_visible(self):
        snap = snapshot(self.doc)
        self.doc["album"]["brand"] = "新名義"
        plan = prepare(snap, self.doc)
        self.assertEqual(plan["overwrites"], [{"cell": "Albums!F2", "field": "brand",
                                               "before": "北庭音楽室", "after": "新名義"}])

    def test_new_album_keeps_jobs_untouched(self):
        api = FakeSheets(self.snap)
        push(api, self.doc, prepare(self.snap, self.doc)["apply_token"])
        self.assertEqual(table_rows(api.state, "Jobs"), table_rows(self.snap, "Jobs"))

    def test_new_rows_append_after_last_used(self):
        rows = table_rows(self.snap, "Evidence")
        rows.insert(1, {})
        api = FakeSheets(self.snap)
        push(api, self.doc, prepare(self.snap, self.doc)["apply_token"])
        self.assertEqual(table_rows(api.state, "Evidence")[1], {})

    def test_capacity(self):
        self.snap["sheets"][2]["properties"]["gridProperties"]["rowCount"] = 4
        with self.assertRaisesRegex(ValueError, "行数"):
            prepare(self.snap, self.doc)

    def test_edited_value_fails_verification(self):
        tables = to_rows(self.doc)
        tables["Tracks"][1][4] = "変更あり"
        with self.assertRaisesRegex(ValueError, "一致"):
            verify(tables, self.doc)


if __name__ == "__main__":
    unittest.main()
