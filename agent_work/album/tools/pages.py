"""Produce a proposed file set from a single, validated issue. No writes."""
import html
import re
import unicodedata
from itertools import groupby
from urllib.parse import quote, urlsplit

from tables import DATA, from_rows
from validate import require_valid

ALBUM = "トラック 曲名 ボーカル 作品 種別 作詞 作曲 編曲 その他 年".split()
SOUNDTRACK = "トラック 曲名 ボーカル 種別 作詞 作曲 編曲 再生時間 その他".split()
NUMERIC_REF = re.compile(r"&#(?:[0-9]{1,7}|[xX][0-9a-fA-F]{1,6});")
MARKDOWN_ESCAPE = str.maketrans({c: "\\" + c for c in "\\*_[]{}" + chr(96)})
FILE_MAP = str.maketrans('/\\:*?"<>|#%', '／＼：＊？”＜＞｜＃％')


class Pending(Exception):
    """Known reason for waiting. Messages must not contain sheet values."""


def plain_text(value):
    # Decode only complete numeric references, once, before removing line breaks.
    s = NUMERIC_REF.sub(lambda m: html.unescape(m[0]), str(value))
    return re.sub(r"[\x00-\x1f\x7f]+", " ", s).strip()


def text(value):
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(map(text, value))
    s = plain_text(value).translate(MARKDOWN_ESCAPE)
    # Keep ordinary punctuation readable. Protect literal entities, HTML and emoji codes.
    s = re.sub(r"&(?=#|[a-zA-Z][a-zA-Z0-9]*;)", "&amp;", s)
    s = s.replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r":(?=[\w+-]+:)", "&colon;", s)


def link(item, *, label_text=text):
    url = item["url"]
    parsed = urlsplit(url)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or "\\" in url or re.search(r"[\x00-\x20]", url)):
        raise ValueError("invalid link")
    return "[" + label_text(item["label"]) + "](" + quote(url, safe=":/?#&=%+;,~$@-") + ")"


def key(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def table_line(cells):
    return "| " + " | ".join(text(v).replace("|", r"\|") for v in cells) + " |"


def render(doc):
    album, tracks = doc["album"], doc["tracks"]
    ost = album["layout"] == "soundtrack"
    columns = SOUNDTRACK if ost else ALBUM
    works = list(dict.fromkeys(t["work"] for t in tracks if t["work"]))
    heading = text(album["title"]).replace("#", r"\#")
    lines = ["# " + heading, "", "## 収録曲", ""]
    for disc, group in groupby(tracks, lambda t: t["disc"]):
        if tracks[-1]["disc"] > 1:
            lines += [f"### DISC {disc}", ""]
        lines += [table_line(columns), "|" + "---|" * len(columns)]
        for t in group:
            number = t["number"] or ""
            if re.fullmatch("[0-9]", number):
                number = "0" + number
            notes = [n["text"] for n in t["notes"]]
            if t["version"] and key(t["version"]) not in key(t["title"]):
                notes.insert(0, t["version"])
            row = [number, t["title"], t["vocals"]]
            if not ost:
                row.append(t["work"])
            elif len(works) > 1 and t["work"]:
                notes.insert(0, t["work"])
            row += [t["category"], t["lyricists"], t["composers"], t["arrangers"]]
            if ost:
                row += [t["duration"], notes]
            else:
                # The year is selected during research, including off-cycle releases.
                row += [notes, t["published_year"]]
            lines.append(table_line(row))
        lines.append("")
    lines += ["## その他", ""]
    brand = album["brand"]
    if works and (ost or len(works) == 1):
        lines.append("- 作品/ブランド : " + text(works) + " / " + text(brand))
    elif brand:
        lines.append("- ブランド : " + text(brand))
    lines.extend("- " + link(item) for item in album["links"])
    for label, field in [("メディア", "media"), ("品番", "catalog")]:
        if album[field]:
            lines.append(f"- {label} : " + text(album[field]))
    for date in album["dates"] or []:
        event = date["event"]
        title = event + "日" if event in ("発売", "配信", "頒布", "先行頒布", "再販") else event
        lines.append("- " + text(title) + " : " + date["date"].replace("-", "/"))
    lines.extend("- " + text(n["text"]) for n in album["notes"])
    return "\n".join(lines) + "\n"


def page_path(album):
    if not album["dates"]:
        raise Pending("商品日付なし。配置年を要確認")
    year = min(d["date"][:4] for d in album["dates"])
    folder = year if int(year) >= 2018 else "before"
    name = plain_text(album["title"]).translate(FILE_MAP).strip(" .")
    if not name or len(name.encode()) > 252 or key(name) == "index":
        raise ValueError("invalid filename")
    return f"docs/{folder}/音源個別/{name}.md"


def existing(root):
    names = set()
    for page in root.glob("docs/*/音源個別/*.md"):
        names.add(key(page.stem))
        with page.open(encoding="utf-8-sig") as stream:
            heading = next((s[2:] for s in stream if s.startswith("# ")), "")
            if heading:
                # Recognize both old entity-encoded headings and new Markdown escapes.
                heading = re.sub(r"\\([\\*_{}\[\]#\x60])", r"\1", heading)
                names.add(key(html.unescape(heading)))
    return names


def ready(tables, number):
    header, *rows = tables["Albums"]
    selected = []
    for row in rows:
        fields = dict(zip(header, row))
        issue = fields.get("issue")
        if issue == number or str(issue).strip().lstrip("#0") == str(number):
            selected.append(fields)
    if not selected:
        raise Pending("Albums 未登録")
    if any((r.get("phase"), r.get("state")) != ("Verify", "Ready") for r in selected):
        raise Pending("全商品の Verify / Ready 待ち")
    docs = []
    for row in selected:
        aid = row.get("album_id")
        if not isinstance(aid, str) or not aid.strip() or aid.strip().startswith("DEMO-"):
            raise ValueError("invalid album id")
        # Isolate malformed rows of unrelated products before the typed conversion.
        subset = {}
        for tab in DATA:
            cols, *values = tables[tab]
            i = cols.index("album_id")
            subset[tab] = [cols] + [r for r in values if r[i] == aid]
        doc = from_rows(subset, aid, draft=True)
        require_valid(doc, strict=True)
        if doc["issue"] != number:
            raise ValueError("issue mismatch")
        docs.append(doc)
    return docs


def attach(source, title, filename):
    """Change only a single unlinked, exact title in the second column."""
    if any(c in title for c in "|\n\r[]") or "|" in plain_text(title):
        return source
    pattern = re.compile(r"^(\|[^|\r\n]+\|[ \t]*)" + re.escape(title)
                         + r"(?=[ \t]*\|)", re.MULTILINE)
    if len(pattern.findall(source)) != 1:
        return source
    url = "./音源個別/" + quote(filename)
    return pattern.sub(lambda m: m[1] + "[" + text(title) + "](" + url + ")", source)


def propose(root, docs, taken):
    files, names, linked = {}, set(), 0
    issue_destinations = set()
    for doc in docs:
        title = doc["album"]["title"]
        path = page_path(doc["album"])
        directory, filename = path.rsplit("/", 1)
        keys = {key(plain_text(title)), key(filename[:-3])}
        # Distinct editions in one issue may share a title across destination directories.
        # Existing pages and proposals from other issues still reserve their names globally.
        destinations = {(directory, name) for name in keys}
        if taken & keys or issue_destinations & destinations or (root / path).exists():
            raise Pending("同名ページあり。重複を要確認")
        issue_destinations.update(destinations)
        names.update(keys)
        files[path] = render(doc)
        index = path.split("/音源個別/")[0] + "/音源.md"
        if (root / index).is_file():
            before = files.get(index) or (root / index).read_bytes().decode("utf-8")
            after = attach(before, title, filename)
            if after != before:
                files[index] = after
                linked += 1
    return files, names, linked
