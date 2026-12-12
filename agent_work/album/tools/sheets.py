"""Offline conversion, reviewable Sheets v4 plans, and optional authenticated I/O."""
import argparse
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from grid import digest, job_request, make_plan, unpack, verify
from tables import HEADERS, compact, from_rows, to_rows
from validate import loads, read, require_valid


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class GoogleSheets:
    def __init__(self, sheet_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sheet_id):
            raise ValueError("スプレッドシート ID のみを指定してください")
        self.sheet_id = sheet_id
        self.url = "https://sheets.googleapis.com/v4/spreadsheets/" + sheet_id
        self.token = os.getenv("GOOGLE_SHEETS_ACCESS_TOKEN")
        if not self.token:
            raise ValueError("GOOGLE_SHEETS_ACCESS_TOKEN が未設定です")

    def request(self, suffix, data=None):
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        req = Request(self.url + suffix, data=data, headers=headers)
        try:
            with build_opener(NoRedirect).open(req, timeout=90) as resp:
                return loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            raise ValueError(f"Sheets API HTTP {exc.code}。権限・入力・反映状態を確認") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise ValueError("Sheets API 通信失敗。再送前に反映状態を確認してください") from None

    def snapshot(self):
        ranges = [f"'{tab}'!A:{chr(64 + len(header))}" for tab, header in HEADERS.items()]
        fields = ("spreadsheetId,sheets(properties(sheetId,title,gridProperties(rowCount)),"
                  "data(startRow,startColumn,rowData(values(userEnteredValue,effectiveValue))))")
        result = self.request("?" + urlencode({"ranges": ranges, "fields": fields}, doseq=True))
        if result.get("spreadsheetId") != self.sheet_id:
            raise ValueError("取得したシート ID が一致しません")
        return result

    def write(self, requests):
        if requests:
            self.request(":batchUpdate", compact({"requests": requests}).encode("utf-8"))


def prepare(snapshot, doc, allow_clear=False, job_id=None):
    require_valid(doc, strict=doc["state"] == "Ready")
    tables, meta = unpack(snapshot)
    plan = make_plan(tables, meta, doc, allow_clear=allow_clear)
    if job_id:
        job_request(tables, meta, job_id, doc["album_id"])
    plan["finish_job"] = job_id
    plan["spreadsheet_id"] = snapshot.get("spreadsheetId")
    # Bind the review to the spreadsheet, all four tables, their positions and the exact delta.
    plan["apply_token"] = digest([tables, meta, plan])
    return plan


def push(api, doc, token, allow_clear=False, job_id=None):
    if doc["album_id"].startswith("DEMO-"):
        raise ValueError("練習用 DEMO- データはオンライン送信できません")
    before = api.snapshot()
    plan = prepare(before, doc, allow_clear, job_id)
    if token != plan["apply_token"]:
        raise ValueError("差分・シート・オプションが変わりました。再取得して比較してください")
    # Never execute arbitrary requests from a plan file. Rebuild from validated data.
    api.write(plan["requests"])
    tables, meta = unpack(api.snapshot())
    verify(tables, doc)
    if job_id:
        old, old_meta = unpack(before)
        if tables["Jobs"] != old["Jobs"] or meta["Jobs"] != old_meta["Jobs"]:
            raise ValueError("保存後に Jobs の競合を検出。完了処理を停止")
        requests = job_request(tables, meta, job_id, doc["album_id"])
        if requests:
            api.write(requests)
            final, _ = unpack(api.snapshot())
            verify(final, doc)
            expected_jobs = [row.copy() for row in tables["Jobs"]]
            target = requests[0]["updateCells"]["range"]
            expected_jobs[target["startRowIndex"]][target["startColumnIndex"]] = "Done"
            if final["Jobs"] != expected_jobs:
                raise ValueError("Jobs の完了を確認できません")
    return {"verified": doc["album_id"], "changed_cells": len(plan["cells"]),
            "tracks": len(doc["tracks"]), "sources": len(doc["sources"]), "job": job_id}


def parser():
    cli = argparse.ArgumentParser(description="調査 JSON と Google Sheets の相互変換")
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("pack", help="調査 JSON → 3表の二次元配列").add_argument("document")
    sub.add_parser("snapshot", help="Sheets API から全4表を読み出す").add_argument("sheet_id")
    for name in ("unpack", "pull"):
        p = sub.add_parser(name, help="二次元配列または GridData から1商品を復元")
        p.add_argument("input", help="unpack は pack の出力、pull は snapshot の出力")
        p.add_argument("album_id")
        p.add_argument("--draft", action="store_true", help="修復用。内容の整合性検査を保留")
    p = sub.add_parser("verify", help="保存後のスナップショットと調査 JSON を比較")
    p.add_argument("input")
    p.add_argument("document")
    for name in ("plan", "push"):
        p = sub.add_parser(name, help="差分をプレビュー" if name == "plan" else "確認した差分を反映して再読")
        p.add_argument("input", help="plan は snapshot ファイル、push はシート ID")
        p.add_argument("document")
        p.add_argument("--allow-clear", action="store_true", help="明示的な null への変更を許可")
        p.add_argument("--job-id", help="再読成功後に既存の Running ジョブを Done にする")
        if name == "push":
            p.add_argument("--apply", required=True, help="plan の apply_token")
    return cli


def dispatch(args):
    cmd = args.command
    if cmd == "snapshot":
        result = GoogleSheets(args.sheet_id).snapshot()
        unpack(result)
        return result
    if cmd in ("unpack", "pull"):
        data = read(args.input)
        if cmd == "pull":
            data, _ = unpack(data)
        if args.draft:
            print("修復用の未検証データです。保存前に再検証してください。", file=sys.stderr)
        return from_rows(data, args.album_id, draft=args.draft)
    doc = read(args.document)
    warnings = require_valid(doc)
    for msg in warnings:
        print("WARN", msg, file=sys.stderr)
    if cmd == "pack":
        return to_rows(doc)
    if cmd == "verify":
        tables, _ = unpack(read(args.input))
        verify(tables, doc)
        return {"verified": doc["album_id"]}
    if cmd == "plan":
        return prepare(read(args.input), doc, args.allow_clear, args.job_id)
    return push(GoogleSheets(args.input), doc, args.apply, args.allow_clear, args.job_id)


def main():
    args = parser().parse_args()
    try:
        result = dispatch(args)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        print("ERROR", exc, file=sys.stderr)
        if args.command == "push":
            print("書き込み後に停止した可能性もあります。最新のシートを再取得してください。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
