"""Validate one ensonglog album per JSON document. No network access."""
import argparse
import datetime
import json
import re
import sys
from collections import Counter
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schema/album.schema.json").read_text(encoding="utf-8"))
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"JSON キー重複 {key!r}")
        obj[key] = value
    return obj


def reject_number(token):
    raise ValueError(f"JSON で使用できない数値 {token}")


def loads(text):
    return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_number)


def read(path):
    return loads(sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig"))


def check_record(obj, path, kind, ids, errors):
    fields = SCHEMA["$defs"][kind + "Basis"]["properties"]["fields"]["items"]["enum"]
    seen = {}
    for section in ("basis", "gaps", "notes", "links"):
        for i, entry in enumerate(obj.get(section, [])):
            where = f"{path}.{section}[{i}]"
            for ref in entry.get("refs", []):
                if ref not in ids:
                    errors.append(f"{where}.refs 未定義の出典 {ref!r}")
            for field in entry.get("fields", []):
                if field in seen:
                    errors.append(f"{where} {field} が {seen[field]} と重複")
                seen[field] = where
                if field not in obj:
                    errors.append(f"{where} 省略した {field} を指定")
                elif (obj[field] is None) != (section == "gaps"):
                    expected = "gaps" if obj[field] is None else "basis"
                    errors.append(f"{path}.{field} は {expected} に割り当てる")
    for field in fields:
        if field in obj and field not in seen:
            errors.append(f"{path}.{field} の basis / gaps がない")


def check_counts(doc, errors, warnings):
    tracks = doc["tracks"]
    counts = doc["album"]["track_counts"]
    incomplete = errors if doc["state"] == "Ready" else warnings
    actual = Counter()
    previous = (0, 0)
    seen = set()
    for i, track in enumerate(tracks):
        disc, pos = key = track["disc"], track["position"]
        if key in seen:
            errors.append(f"$.tracks[{i}] DISC {disc} position {pos} が重複")
        elif key < previous:
            errors.append(f"$.tracks[{i}] disc / position の順序が逆")
        elif pos != actual[disc] + 1 or disc > previous[0] + 1:
            incomplete.append(f"$.tracks[{i}] DISC {disc} position {pos} の前に欠落")
        seen.add(key)
        previous = key
        actual[disc] += 1
    if not counts:
        return
    total, by = counts["total"], counts["by_disc"]
    if by and total is not None and sum(by) != total:
        errors.append("$.album.track_counts の total と by_disc の合計が不一致")
    if total is not None and len(tracks) != total:
        incomplete.append(f"$.tracks 全{total}曲に対し {len(tracks)} 行")
    if by and actual != Counter(dict(enumerate(by, 1))):
        incomplete.append(f"$.album.track_counts.by_disc 公称 {by} と実数 {dict(actual)} が不一致")


def check(doc):
    errors = [f"{e.json_path} {e.message}" for e in VALIDATOR.iter_errors(doc)]
    warnings = []
    if errors:
        return errors, warnings
    if doc["album_id"].strip() != doc["album_id"]:
        errors.append("$.album_id 前後に空白")
    ids = set()
    for i, source in enumerate(doc["sources"]):
        key = source["id"]
        if key in ids or key.strip() != key:
            errors.append(f"$.sources[{i}].id 重複または前後に空白 {key!r}")
        ids.add(key)
    album = doc["album"]
    check_record(album, "$.album", "album", ids, errors)
    for i, event in enumerate(album["dates"] or []):
        value = event["date"]
        try:
            datetime.date.fromisoformat(value + "-01" * (2 - value.count("-")))
        except ValueError:
            errors.append(f"$.album.dates[{i}].date 実在しない日付 {value!r}")
    check_counts(doc, errors, warnings)
    for i, t in enumerate(doc["tracks"]):
        path = f"$.tracks[{i}]"
        check_record(t, path, "track", ids, errors)
        duration = t.get("duration")
        if duration and not re.fullmatch(r"[0-9]+:(?:[0-5][0-9]:)?[0-5][0-9]", duration):
            errors.append(f"{path}.duration m:ss または h:mm:ss を指定")
        # Linguistic guesses are review hints, never automatic corrections.
        if re.search(r"(収録曲|提供曲|書き下ろし曲?)$", t["version"] or ""):
            warnings.append(f"{path}.version 用途・注記の混入を確認")
        if t["work"] and (t["work"] in (t["vocals"] or [])
                          or t["work"] == album["title"]
                          or t["category"] in ("提供曲", "書き下ろし", "書き下ろし曲")):
            warnings.append(f"{path}.work 提供先や本盤を関連作品にしていないか確認")
        for field in ("work", "version"):
            if t[field] is None and t[field + "_year"] is not None:
                warnings.append(f"{path}.{field}_year 対応する {field} が空欄")
        if t["published_year"] and t["version_year"] and t["published_year"] > t["version_year"]:
            warnings.append(f"{path}.version_year 原曲の公開年より早い")
    return errors, warnings


def require_valid(doc, strict=False):
    errors, warnings = check(doc)
    if errors or (strict and warnings):
        raise ValueError("\n".join(errors + (warnings if strict else [])))
    return warnings


def main():
    parser = argparse.ArgumentParser(description="音源調査 JSON を検査。- は標準入力。")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--strict", action="store_true", help="警告も失敗とする")
    parser.add_argument("--ready", action="store_true", help="Ready 以外は失敗")
    parser.add_argument("--json", action="store_true", help="診断を JSON 配列で出力")
    args = parser.parse_args()
    reports = []
    for name in args.files:
        try:
            doc = read(name)
            errors, warnings = check(doc)
            if args.ready and isinstance(doc, dict) and doc.get("state") != "Ready":
                errors.append("$.state Ready が必要")
        except (ValueError, OSError, RecursionError) as exc:
            errors, warnings = [str(exc)], []
        ok = not errors and not (args.strict and warnings)
        reports.append(dict(file=name, ok=ok, errors=errors, warnings=warnings))
        if not args.json:
            print("OK" if ok else "NG", name)
            for msg in errors:
                print("  ERROR", msg)
            for msg in warnings:
                print("  WARN ", msg)
    if args.json:
        print(json.dumps(reports, indent=2, ensure_ascii=False))
    return int(any(not r["ok"] for r in reports))


if __name__ == "__main__":
    sys.exit(main())
