"""Google Sheets v4 GridData reader and bounded, deterministic update planner."""
from copy import deepcopy
import hashlib
import json

from tables import DATA, HEADERS, NESTED, from_rows, index, to_rows, validate_headers
from validate import loads, require_valid


def digest(value):
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def unpack(snapshot):
    tables, meta = {}, {}
    for sheet in snapshot["sheets"]:
        props = sheet["properties"]
        tab = props["title"]
        if tab not in HEADERS:
            continue
        blocks = sheet.get("data", [])
        if (tab in tables or len(blocks) != 1 or blocks[0].get("startRow", 0)
                or blocks[0].get("startColumn", 0)):
            raise ValueError(f"{tab} A1 起点で一括取得してください")
        width = len(HEADERS[tab])
        rows = []
        for i, row in enumerate(blocks[0].get("rowData", []), 1):
            values = []
            for j, c in enumerate(row.get("values", [])[:width]):
                u = c.get("userEnteredValue", {})
                if not u:
                    if c.get("effectiveValue"):
                        raise ValueError(f"{tab}!{chr(65+j)}{i} 展開された値を保護")
                    values.append(None)
                elif "stringValue" in u:
                    values.append(u["stringValue"] or None)
                elif "numberValue" in u:
                    values.append(u["numberValue"])
                else:
                    raise ValueError(f"{tab}!{chr(65+j)}{i} 数式や真偽値のある範囲は更新不可")
            rows.append(values + [None] * (width - len(values)))
        validate_headers(tab, rows)
        tables[tab] = rows
        meta[tab] = (props["sheetId"], props["gridProperties"]["rowCount"])
    if set(tables) != set(HEADERS) or len({sid for sid, _ in meta.values()}) != len(HEADERS):
        raise ValueError("Jobs / Albums / Tracks / Evidence を各1シート取得してください")
    return tables, meta


def as_cell(value):
    if value is None:
        return {}
    key = "numberValue" if type(value) is int else "stringValue"
    return {"userEnteredValue": {key: value}}


def diff_row(sheet_id, row, old, new):
    # Use only contiguous changed cells. A broad range can clear unrelated values.
    i = 0
    while i < len(old):
        if old[i] == new[i]:
            i += 1
            continue
        first = i
        while i < len(old) and old[i] != new[i]:
            i += 1
        yield {"updateCells": {
            "range": {"sheetId": sheet_id, "startRowIndex": row - 1, "endRowIndex": row,
                      "startColumnIndex": first, "endColumnIndex": i},
            "rows": [{"values": [as_cell(v) for v in new[first:i]]}],
            "fields": "userEnteredValue"}}


def canonical(doc):
    # Source ids define identity. The order in Evidence may differ from the input.
    return {**doc, "sources": sorted(doc["sources"], key=lambda s: s["id"])}


def verify(tables, doc):
    actual = from_rows(tables, doc["album_id"])
    if canonical(actual) != canonical(doc):
        raise ValueError("読み戻し結果が調査 JSON と一致しません。再送前に最新の差分を確認してください")


def same_json(left, right):
    """Ignore harmless whitespace/object-key changes in existing JSON cells."""
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    try:
        return digest(loads(left)) == digest(loads(right))
    except ValueError:
        return False


def make_plan(tables, meta, doc, *, allow_clear=False):
    aid = doc["album_id"]
    warnings = require_valid(doc, strict=doc["state"] == "Ready")
    incoming = to_rows(doc)
    expected = deepcopy(tables)
    requests, changes, clears, overwrites = [], [], [], []
    for tab in DATA:
        existing = index(tab, tables[tab], aid)
        proposed = index(tab, incoming[tab], aid)
        if existing.keys() - proposed.keys():
            raise ValueError(f"{tab} 既存行が入力にありません。商品全体へ統合してください")
        header = tables[tab][0]
        sheet_id, capacity = meta[tab]
        # Allocate after the last populated row, never into a gap between records.
        end = max(i for i, row in enumerate(tables[tab], 1) if any(v is not None for v in row))
        for key, (_, record) in proposed.items():
            if key in existing:
                row, prior = existing[key]
                if tab == "Evidence" and (prior["ref"], prior["kind"]) != (record["ref"], record["kind"]):
                    raise ValueError(f"{tab}!{row} 出典 ID を別資料へ流用できません")
                if tab == "Albums" and prior["issue"] is not None and prior["issue"] != record["issue"]:
                    raise ValueError(f"Albums!{row} 同一商品 ID の Issue が変わっています")
            else:
                end += 1
                row = end
                if row > capacity:
                    raise ValueError(f"{tab} の行数が不足。書式付きの空行を追加してください")
                if row > len(expected[tab]):
                    expected[tab].append([None] * len(header))
            old = expected[tab][row - 1]
            new = [record[k] for k in header]
            for j, (before, after) in enumerate(zip(old, new)):
                if before != after and header[j] in NESTED and same_json(before, after):
                    new[j] = before
                    continue
                if before != after:
                    addr = f"{tab}!{chr(65+j)}{row}"
                    changes.append(addr)
                    if before is not None:
                        overwrites.append({"cell": addr, "field": header[j],
                                           "before": before, "after": after})
                    if after is None:
                        clears.append(addr)
            requests.extend(diff_row(sheet_id, row, old, new))
            expected[tab][row - 1] = new
    verify(expected, doc)
    if clears and not allow_clear:
        raise ValueError("空欄化を含むため停止。対象確認後に --allow-clear を指定 " + ", ".join(clears))
    return {"album_id": aid, "warnings": warnings, "cells": changes, "clears": clears,
            "overwrites": overwrites, "requests": requests}


def job_request(tables, meta, job_id, aid):
    """Return a separate post-verification request. Never update memo or attempts."""
    jobs = index("Jobs", tables["Jobs"])
    if (job_id,) not in jobs:
        raise ValueError("指定された job_id がありません")
    row, job = jobs[(job_id,)]
    if job["album_id"] != aid or job["status"] not in ("Running", "Done"):
        raise ValueError("ジョブの商品 ID または状態を確認してください")
    old = tables["Jobs"][row - 1]
    new = old.copy()
    new[tables["Jobs"][0].index("status")] = "Done"
    return list(diff_row(meta["Jobs"][0], row, old, new))
