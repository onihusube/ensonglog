"""No live GitHub or Google calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import album_pr as pr
import pages
from tables import HEADERS, to_rows
from validate import read


def product(n, suffix="", example="complete"):
    doc = read(ROOT / "examples" / (example + ".json"))
    doc.update(issue=n, album_id=f"A{n}{suffix}")
    doc["album"]["title"] += f" {n}{suffix}"
    return doc


def snapshot(*docs):
    data = {k: [v] for k, v in HEADERS.items()}
    for doc in docs:
        for name, rows in to_rows(doc).items():
            data[name].extend(rows[1:])
    return data


class Pages(unittest.TestCase):
    def test_year_and_version(self):
        doc = product(1)
        track = doc["tracks"][0]
        track.update(number="7", published_year=2016, work_year=2014, version_year=2024,
                     title="花 (Re:arrange)", version="Re:arrange")
        body = pages.render(doc)
        self.assertIn("| 07 | 花 (Re:arrange)", body)
        self.assertIn("| 2016 |", body)
        self.assertNotIn("2014", body)
        self.assertNotIn("2024", body)
        self.assertEqual(body.count("Re:arrange"), 1)
        self.assertIn("2016/2014", pr.description(1, [doc], 0))
        track["published_year"] = None
        self.assertTrue(pages.render(doc).splitlines()[6].endswith("|  |"))

    def test_ost(self):
        doc = product(1)
        doc["album"]["layout"] = "soundtrack"
        doc["tracks"][0]["duration"] = "3:21"
        doc["tracks"].append(dict(doc["tracks"][0], disc=2, number="11"))
        body = pages.render(doc)
        self.assertEqual(body.count("### DISC "), 2)
        self.assertIn("| 11 |", body)
        self.assertIn("作品/ブランド : 星丘の時計塔 / 水辺レコード", body)
        self.assertIn("3:21", body)
        self.assertNotIn("| 年 |", body)
        self.assertTrue(all(line.count("|") == 10 for line in body.splitlines() if line.startswith("|")))

    def test_path_and_escape(self):
        doc = product(1)
        album = doc["album"]
        album.update(title="../../a\\b#c", dates=[{"event": "発売", "date": "2017"}])
        path = pages.page_path(album)
        self.assertTrue(path.startswith("docs/before/音源個別/"))
        self.assertEqual(len(path.split("/")), 4)
        doc["tracks"][0]["title"] = "<script>|\n[x](javascript:bad){#attr}"
        body = pages.render(doc)
        self.assertNotIn("<script>", body)
        self.assertNotIn("[x]", body)
        self.assertIn(r"&lt;script&gt;\| \[x\](javascript:bad)\{#attr\}", body)
        self.assertNotIn("basis", body)
        self.assertNotIn(doc["review"][0], body)
        for url in ["javascript:bad", "https://user@foo/", "https://"]:
            with self.assertRaises(ValueError):
                pages.link({"label": "x", "url": url})
        self.assertIn("%29", pages.link({"label": "x", "url": "https://example.org/a)"}))

    def test_readable_page_and_index(self):
        doc = product(1)
        title = "ENCORE! VOCAL COLLECTION & more"
        doc["album"].update(title=title, links=[
            dict(label="Shop & info!", url="https://example.org/?a=1&b=2", refs=["B"])],
            notes=[dict(text="2025 & 2026!", refs=["C"])])
        doc["tracks"][0].update(title="Bon Voy@ge!", work="まいてつLastRun!!",
                                vocals=["A&B", "歌手#2"])
        body = pages.render(doc)
        self.assertIn("# " + title + "\n", body)
        self.assertIn("| Bon Voy@ge! | A&B, 歌手#2 | まいてつLastRun!! |", body)
        self.assertIn("[Shop & info!](https://example.org/?a=1&b=2)", body)
        self.assertIn("- 2025 & 2026!", body)
        self.assertNotIn("&#", body)
        self.assertIn(f"[{title}](./音源個別/a.md)",
                      pages.attach(f"| 1 | {title} |  |\n", title, "a.md"))

    def test_decode_before_escaping_not_after_rendering(self):
        doc = product(1)
        doc["album"]["title"] = "A&#38;B&#x21;"
        doc["tracks"][0]["title"] = "&#60;script&#62;&#x7C;&#10;&#91;x&#93;(bad)&#x1F3B5;"
        body = pages.render(doc)
        self.assertTrue(body.startswith("# A&B!\n"))
        self.assertIn(r"| &lt;script&gt;\| \[x\](bad)🎵 |", body)
        self.assertNotIn("&#", body)
        self.assertTrue(pages.page_path(doc["album"]).endswith("/A&B!.md"))
        self.assertEqual(pages.text("&#38;#33;"), "&amp;#33;")
        self.assertEqual(pages.text(":heart: &lt;"), "&colon;heart: &amp;lt;")

    def test_old_and_new_heading_escapes(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            folder = root / "docs/2025/音源個別"
            folder.mkdir(parents=True)
            (folder / "old.md").write_text("# A&#33; B&#38;C\n", encoding="utf-8")
            (folder / "new.md").write_text("# D\\*E &lt;F&gt;\\#\n", encoding="utf-8")
            self.assertTrue({"a! b&c", "d*e <f>#"} <= pages.existing(root))

    def test_link_unique(self):
        row = "| 04/06 | 青い時計 | A |\r\n"
        self.assertIn("a%20b.md)", pages.attach(row, "青い時計", "a b.md"))
        for source in [row * 2, row.replace("時計", " 時計"), row.replace("青い時計", "[青い時計](x)")]:
            self.assertEqual(source, pages.attach(source, "青い時計", "a.md"))

    def test_no_partial_issue(self):
        data = snapshot(product(11), product(11, "-2"))
        self.assertEqual(len(pages.ready(data, 11)), 2)
        data["Albums"][2][4] = "Working"
        with self.assertRaises(pages.Pending):
            pages.ready(data, 11)
        with self.assertRaises(pages.Pending):
            pages.ready(data, 12)
        data["Albums"][2][4] = "Ready"
        data["Albums"][2][1] = "11"
        with self.assertRaises(ValueError):
            pages.ready(data, 11)

    def test_reject_duplicates_and_demo(self):
        doc = product(2)
        with self.assertRaises(ValueError):
            pages.ready(snapshot(doc, doc), 2)
        doc["album_id"] = "DEMO-2"
        with self.assertRaises(ValueError):
            pages.ready(snapshot(doc), 2)

    def test_no_date_or_existing(self):
        doc = product(5)
        with TemporaryDirectory() as td:
            root = Path(td)
            old = root / "docs/2020/音源個別/x.md"
            old.parent.mkdir(parents=True)
            old.write_text("# 青い時計 5\n", encoding="utf-8")
            with self.assertRaises(pages.Pending):
                pages.propose(root, [doc], pages.existing(root))
            doc["album"]["dates"] = None
            with self.assertRaises(pages.Pending):
                pages.page_path(doc["album"])


class Flow(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.gh = pr.GitHub("owner/project", "test")
        self.calls = []
        self.refs, self.pulls = {}, {}
        self.targets = [1, 2, 3]
        self.gh.api = self.api
        self.tables = snapshot(product(1), product(2), product(3))
        sheet = patch.object(pr, "read_sheet", side_effect=lambda: self.tables)
        self.sheet = sheet.start()
        self.addCleanup(sheet.stop)
        log = patch.object(pr, "report")
        self.log = log.start()
        self.addCleanup(log.stop)

    def api(self, path, data=None):
        if data:
            self.calls.append((path, data))
        if path.startswith("/issues?"):
            return [{"number": n} for n in self.targets]
        if path.startswith("/issues/"):
            return {"state": "open", "title": "元の Issue 名", "labels": [{"name": "album-pr"}]}
        if path.startswith("/pulls?"):
            head = parse_qs(urlsplit(path).query)["head"][0].split(":")[1]
            return self.pulls.get(head, [])
        if path.startswith("/git/ref/heads/"):
            return self.refs.get(path.removeprefix("/git/ref/heads/"))
        if path == "/git/trees":
            self.files = [{"filename": x["path"], "sha": pr.blob_id(x["content"])}
                          for x in data["tree"]]
            return {"sha": "new-tree"}
        if path == "/git/commits":
            self.commit = {"commit": data, "parents": [{"sha": "base"}], "files": self.files}
            return {"sha": "commit"}
        if path == "/git/refs":
            self.refs[data["ref"].removeprefix("refs/heads/")] = {"object": {"sha": "commit"}}
            return {}
        if path == "/commits/commit":
            return self.commit
        if path == "/pulls":
            self.pulls[data["head"]] = [{"number": 99}]
            return {"number": 99}
        self.fail(path)

    def execute(self, dry=False):
        return pr.run(self.gh, self.root, "base", "tree", "master", "album-pr", dry)

    def test_paginated(self):
        self.gh.api = Mock(side_effect=[
            [{"number": n} for n in range(1, 100)] + [{"number": 100, "pull_request": {}}],
            [{"number": 101}]])
        self.assertEqual(self.gh.targets("album pr"), list(range(1, 100)) + [101])
        self.assertIn("labels=album+pr", self.gh.api.call_args.args[0])
        self.assertIn("page=2", self.gh.api.call_args.args[0])

    def test_empty(self):
        self.targets = []
        self.assertEqual(self.execute(), 0)
        self.sheet.assert_not_called()
        self.assertFalse(self.calls)

    def test_dry(self):
        self.assertEqual(self.execute(True), 0)
        self.sheet.assert_called_once()
        self.assertFalse(self.calls)

    def test_multi_and_recheck(self):
        self.tables = snapshot(product(1), product(1, "-2"), product(3))
        idx = self.root / "docs/2025/音源.md"
        idx.parent.mkdir(parents=True)
        idx.write_text("| 日 | 青い時計 1 | a |\n| 日 | 青い時計 1-2 | b |\n", encoding="utf-8")
        self.assertEqual(self.execute(), 0)
        self.sheet.assert_called_once()
        self.assertEqual(set(self.pulls), {"automation/album-1", "automation/album-3"})
        self.assertEqual(len(self.calls), 8)
        tree = self.calls[0][1]
        self.assertEqual(tree["base_tree"], "tree")
        self.assertEqual(len(tree["tree"]), 3)
        self.assertEqual(sum(f["content"].count("](./") for f in tree["tree"]), 2)
        self.assertEqual(self.calls[1][1]["parents"], ["base"])
        self.assertEqual(self.calls[3][1]["base"], "master")
        self.assertEqual(self.calls[3][1]["title"], "元の Issue 名")
        self.assertEqual(self.calls[7][1]["title"], "青い時計 3")
        self.assertIn("Closes #1", self.calls[3][1]["body"])
        self.assertEqual(self.execute(), 0)
        self.assertEqual(len(self.calls), 8)

    def test_pr_uses_plain_album_title(self):
        doc = product(1)
        doc["album"]["title"] = "A&#38;B * Special&#33;"
        self.tables = snapshot(doc)
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.calls[3][1]["title"], "A&B * Special!")
        self.assertIn("Closes #1", self.calls[3][1]["body"])

    def test_issue_17_same_title_cd_and_download_in_different_years(self):
        title = "ENCORE! VOCAL COLLECTION"
        docs = []
        for suffix, media, date, count in [
            ("-1", "CD", "2025-12-31", 5),
            ("-2", "DL", "2026-07-31", 6),
        ]:
            doc = product(17, suffix)
            doc["album"].update(title=title, media=[media],
                                dates=[{"event": "発売", "date": date}],
                                track_counts={"total": count, "by_disc": [count]})
            doc["tracks"] = [dict(doc["tracks"][0], position=i, number=f"{i:02d}")
                             for i in range(1, count + 1)]
            docs.append(doc)

        self.targets = [17]
        self.tables = snapshot(*docs)
        for year, listing in [
            (2025, f"| 12/31 | {title} | GALEX SOFT | C107 |\n"),
            (2026, "| 07/31 | ENCORE! VOCAL COLECTION 配信 | GALEX SOFT | 配信 |\n"),
        ]:
            index = self.root / f"docs/{year}/音源.md"
            index.parent.mkdir(parents=True)
            index.write_text(listing, encoding="utf-8")

        self.assertEqual(self.execute(), 0)
        self.assertEqual(set(self.pulls), {"automation/album-17"})
        self.assertEqual(self.calls[3][1]["title"], title)
        tree = {f["path"]: f["content"] for f in self.calls[0][1]["tree"]}
        for year, count in [(2025, 5), (2026, 6)]:
            body = tree.pop(f"docs/{year}/音源個別/{title}.md")
            self.assertEqual(body.splitlines()[0], f"# {title}")
            self.assertEqual(sum(l.startswith("| ") for l in body.splitlines()), 1 + count)
        self.assertEqual(set(tree), {"docs/2025/音源.md"})
        self.assertIn(f"[{title}](./音源個別/ENCORE%21%20VOCAL%20COLLECTION.md)",
                      tree["docs/2025/音源.md"])

    def test_same_title_and_destination_within_issue_is_still_pending(self):
        cd, download = product(17, "-1"), product(17, "-2")
        cd["album"]["title"] = "青い時計"
        download["album"].update(title="青い時計", media=["DL"])
        self.targets = [17]
        self.tables = snapshot(cd, download)

        self.assertEqual(self.execute(), 0)
        self.assertFalse(self.calls)
        self.log.assert_any_call("#17 保留。同名ページあり。重複を要確認")

    def test_same_title_in_another_issue_is_still_pending(self):
        first, second = product(1), product(2)
        second["album"].update(title=first["album"]["title"],
                               dates=[{"event": "発売", "date": "2026-04-06"}])
        self.targets = [1, 2]
        self.tables = snapshot(first, second)

        self.assertEqual(self.execute(), 0)
        self.assertEqual(set(self.pulls), {"automation/album-1"})
        self.log.assert_any_call("#2 保留。同名ページあり。重複を要確認")

    def test_bad_row_isolated(self):
        self.tables["Tracks"][2][-1] = "bad json"
        self.assertEqual(self.execute(), 1)
        self.assertEqual(set(self.pulls), {"automation/album-1", "automation/album-3"})
        self.assertNotIn("bad json", str(self.log.call_args_list))

    def test_orphan_and_changed_branch(self):
        self.targets = [1]
        self.execute()
        self.assertEqual(self.commit["commit"]["message"], "音源個別ページを追加 (#1)")
        self.pulls.clear()
        self.calls.clear()
        self.assertEqual(self.execute(), 0)
        self.assertEqual([p for p, _ in self.calls], ["/pulls"])
        self.assertEqual(self.calls[0][1]["title"], "青い時計 1")
        self.pulls.clear()
        self.calls.clear()
        self.commit["files"][0]["sha"] = "edited"
        self.assertEqual(self.execute(), 1)
        self.assertFalse(self.calls)

    def test_limit(self):
        with patch.object(pr, "publish", side_effect=pr.Limited) as publish:
            self.assertEqual(self.execute(), 1)
            publish.assert_called_once()

    def test_removed_label(self):
        self.gh.api = lambda p, data=None: (
            {"state": "open", "labels": []} if p.startswith("/issues/") else self.api(p, data))
        self.assertEqual(self.execute(), 0)
        self.assertFalse(self.calls)
