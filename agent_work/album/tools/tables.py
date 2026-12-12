"""Lossless v1 JSON <-> typed cell values. Headers may be reordered."""
import json

from validate import loads, require_valid

HEADERS = {
    "Jobs": "job_id album_id phase scope status attempts input_ref next memo".split(),
    "Albums": ("album_id issue title phase state brand layout media catalog dates "
               "track_counts links notes basis gaps review next schema_version").split(),
    "Tracks": ("album_id disc position number title version vocals work category lyricists "
               "composers arrangers published_year work_year version_year duration "
               "raw_title notes basis gaps").split(),
    "Evidence": "album_id id kind ref locator finding".split(),
}
DATA = ("Albums", "Tracks", "Evidence")
KEYS = {"Albums": ("album_id",), "Tracks": ("album_id", "disc", "position"),
        "Evidence": ("album_id", "id"), "Jobs": ("job_id",)}
TOP = "album_id issue phase state review next schema_version".split()
NESTED = set(("media catalog dates track_counts links notes basis gaps review next "
              "vocals lyricists composers arrangers").split())
INTEGERS = set("issue schema_version disc position published_year work_year version_year attempts".split())


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def cell(value):
    if isinstance(value, (list, dict)):
        value = compact(value)
    if isinstance(value, str) and len(value.encode("utf-16-le")) > 100000:
        raise ValueError("セルの値が長すぎます（50,000 文字を上限とします）")
    if type(value) in (int, float):
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("整数を指定してください")
        if abs(value) > 9007199254740991:
            raise ValueError("正確に保存できる整数の範囲外です")
        return int(value)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"保存できない値 {value!r}")
    return value


def to_rows(doc):
    require_valid(doc)
    aid = doc["album_id"]
    album = {**{key: doc[key] for key in TOP}, **doc["album"]}
    records = {"Albums": [album], "Tracks": doc["tracks"], "Evidence": doc["sources"]}
    return {tab: [HEADERS[tab]] + [
        [cell(aid if col == "album_id" else r.get(col)) for col in HEADERS[tab]]
        for r in records[tab]] for tab in DATA}


def validate_headers(tab, rows):
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], list):
        raise ValueError(f"{tab} ヘッダーが必要")
    header = rows[0]
    if (not all(isinstance(k, str) for k in header)
            or len(header) != len(HEADERS[tab]) or set(header) != set(HEADERS[tab])):
        raise ValueError(f"{tab} ヘッダーの欠落・重複・未知列を確認してください")
    return header


def records(tab, rows, aid=None):
    header = validate_headers(tab, rows)
    for idx, row in enumerate(rows[1:], 2):
        if not isinstance(row, list) or len(row) > len(header):
            raise ValueError(f"{tab}!{idx} 列数または行形式が不正")
        if all(v in (None, "") for v in row):
            continue
        r = dict.fromkeys(header)
        r.update(zip(header, row))
        if not isinstance(r["album_id"], str) or not r["album_id"].strip():
            raise ValueError(f"{tab}!{idx} album_id がないか文字列以外")
        if aid is not None and r["album_id"] != aid:
            continue
        for k, v in r.items():
            if v in (None, ""):
                r[k] = None
            elif k in INTEGERS:
                if type(v) not in (int, float) or (isinstance(v, float) and not v.is_integer()):
                    raise ValueError(f"{tab}!{idx} {k} は数値セルの整数で保存")
                r[k] = cell(v)
            elif not isinstance(v, str):
                raise ValueError(f"{tab}!{idx} {k} は文字列で保存")
        if tab == "Jobs":
            if (not r["job_id"] or r["phase"] not in ("Extract", "Research", "Verify")
                    or r["status"] not in ("Pending", "Running", "Waiting", "Done", "Failed")
                    or r["attempts"] is None or r["attempts"] < 0):
                raise ValueError(f"Jobs!{idx} job_id / phase / status / attempts を確認")
        yield idx, r


def index(tab, rows, aid=None):
    result = {}
    for idx, r in records(tab, rows, aid):
        key = tuple(r[k] for k in KEYS[tab])
        if None in key or key in result:
            raise ValueError(f"{tab}!{idx} キーが空または重複 {key!r}")
        result[key] = (idx, r)
    return result


def decode(tab, idx, row):
    result = row.copy()
    for k, value in row.items():
        if k not in NESTED or value is None:
            continue
        try:
            result[k] = loads(value)
            if not isinstance(result[k], (dict, list)):
                raise ValueError("配列かオブジェクトが必要。null は空セルにする")
        except ValueError as exc:
            raise ValueError(f"{tab}!{idx} {k} の JSON が不正 {exc}") from exc
    return result


def from_rows(tables, aid, *, draft=False):
    groups = {}
    for tab in DATA:
        groups[tab] = [decode(tab, i, r) for i, r in
                       index(tab, tables.get(tab), aid).values()]
    if not groups["Albums"]:
        raise ValueError(f"Albums に {aid!r} がありません")
    album = groups["Albums"][0]
    doc = {k: album.pop(k) for k in TOP}
    doc.update(album=album, tracks=groups["Tracks"], sources=groups["Evidence"])
    for source in doc["sources"]:
        del source["album_id"]
    for t in doc["tracks"]:
        del t["album_id"]
        # Optional duration is distinguishable by its field assignment.
        if (t["duration"] is None and album["layout"] != "soundtrack"
                and isinstance(t["gaps"], list)
                and not any(isinstance(g, dict) and isinstance(g.get("fields"), list)
                            and "duration" in g["fields"] for g in t["gaps"])):
            del t["duration"]
        if t["disc"] is None or t["position"] is None:
            raise ValueError("Tracks の disc / position が必要")
    doc["tracks"].sort(key=lambda t: (t["disc"], t["position"]))
    if not draft:
        require_valid(doc)
    return doc
