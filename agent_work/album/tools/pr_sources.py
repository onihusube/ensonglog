"""Build review links only from evidence cited by accepted album/track data."""
from collections import defaultdict
from itertools import groupby
import os
from pathlib import Path
import re
from urllib.parse import parse_qsl, quote, urlsplit

from pages import link

ROOT = Path(__file__).resolve().parents[3]
PR_ESCAPE = {ord(c): f"&#{ord(c)};" for c in "&<>\\|*_[]{}#!" + chr(96)}
BODY_BUDGET = 60_000  # Leave room for edits in GitHub's PR description.
LABELS = {
    "title": "曲名", "brand": "ブランド", "media": "媒体", "catalog": "品番",
    "dates": "日付", "track_counts": "曲数", "number": "曲番号", "version": "版",
    "vocals": "歌唱", "work": "作品", "category": "種別", "lyricists": "作詞",
    "composers": "作曲", "arrangers": "編曲", "published_year": "採用年",
    "work_year": "作品年", "version_year": "版の初出年", "duration": "曲長",
}
PRIVATE_PARAMS = {"key", "api_key", "apikey", "auth", "access_token", "token",
                  "signature", "sig", "expires", "authkey", "password", "resourcekey"}


def destination(source):
    """Return a link and display name. Never fetch a URL supplied by the sheet."""
    ref = source["ref"].strip()
    if source["kind"] == "input" or re.search(r"[\x00-\x1f\x7f\\]", ref):
        return None
    if source["kind"] == "repo" and not ref.startswith(("http://", "https://")):
        repo, sha = os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GITHUB_SHA", "")
        path, _, anchor = ref.partition("#")
        if (not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch("[a-f0-9]{40}", sha)
                or any(not p or p.startswith(".") for p in path.split("/"))
                or (anchor and not re.fullmatch(r"L\d+(-L\d+)?", anchor))
                or len(path.encode()) > 4095 or any(len(p.encode()) > 255 for p in path.split("/"))
                or not (ROOT / path).is_file()):
            return None
        return f"https://github.com/{repo}/blob/{sha}/{quote(ref, safe='/#')}", Path(path).name
    try:
        url = urlsplit(ref)
        host = (url.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        if (url.scheme not in ("http", "https") or url.username is not None or url.port == 0
                or "." not in host or not re.fullmatch(r"[a-z0-9.-]+", host)
                or host in {"docs.google.com", "drive.google.com", "sheets.googleapis.com"}
                or any(c.isspace() for c in ref)
                or any(k.lower() in PRIVATE_PARAMS or k.lower().startswith(("x-amz-", "x-goog-"))
                       for part in (url.query, url.fragment) for k, _ in parse_qsl(part))):
            return None
        return ref, host
    except ValueError:
        return None


def ranges(positions):
    spans = []
    for _, group in groupby(enumerate(sorted(positions)), lambda pair: pair[1] - pair[0]):
        items = [n for _, n in group]
        start, end = items[0], items[-1]
        spans.append(f"{start:02}" if start == end else f"{start:02}–{end:02}")
    return ", ".join(spans)


def usages(records):
    # Group tracks only when the source substantiates exactly the same fields.
    groups = defaultdict(list)
    for (disc, pos), fields in records.items():
        groups[disc, tuple(sorted(fields))].append(pos)
    for (disc, fields), positions in groups.items():
        where = f"Disc {disc} ・ {ranges(positions)}" if disc else "商品"
        yield f"{where}　{'、'.join(fields)}"


def pr_label(label):
    # Keep the original GitHub table escaping independent of MkDocs.
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", label).strip()
    return re.sub(r":(?=[\w+-]+:)", "&#58;", s.translate(PR_ESCAPE))


def source_rows(doc):
    sources = {s["id"]: destination(s) for s in doc["sources"]}
    uses = defaultdict(lambda: defaultdict(set))
    ids = defaultdict(dict)
    for item in [doc["album"], *doc["tracks"]]:
        location = item.get("disc", 0), item.get("position", 0)
        for section, label in (("basis", None), ("notes", "注記"), ("links", "商品リンク")):
            for entry in item.get(section, []):
                fields = [label] if label else [
                    "商品名" if f == "title" and not location[0] else LABELS[f]
                    for f in entry["fields"]]
                for sid in entry["refs"]:
                    dest = sources[sid]
                    if not dest:
                        continue
                    uses[dest][location].update(fields)
                    if re.fullmatch(r"[\w.-]{1,32}", sid):
                        ids[dest][sid] = None
    for dest, records in uses.items():
        url, name = dest
        label = " · ".join(filter(None, [", ".join(ids[dest]), name]))
        anchor = link({"label": label, "url": url}, label_text=pr_label)
        yield f"| {anchor} | {'<br>'.join(usages(records))} |"


def with_sources(body, docs):
    sections = []
    remaining = BODY_BUDGET - len(body) - 80  # Keep space for an omission notice.
    omitted = 0
    for i, doc in enumerate(docs, 1):
        rows = list(source_rows(doc))
        if not rows:
            continue
        aid = doc["album_id"]
        product = aid if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", aid) else "ID非表示"
        header = ["", "<details>", f"<summary>商品{i}（{product}）の採用根拠</summary>", "",
                  "| 出典 | 対象（盤・収録順）と採用項目 |", "|---|---|"]
        footer = ["", "</details>", ""]
        room = remaining - len("\n".join(header + footer)) - 1
        selected = []
        for row in rows:
            if len(row) + 1 <= room:
                selected.append(row)
                room -= len(row) + 1
            else:
                omitted += 1
        if selected:
            sections.append("\n".join(header + selected + footer))
            remaining = room
    if omitted:
        sections.append(f"\n本文の長さにより根拠リンク {omitted} 件を省略しました。")
    return "\n".join([body, *sections])
