"""Offline tests for the evidence section of newly created album PRs."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import album_pr
import pr_sources
from validate import read, require_valid


def example():
    doc = read(ROOT / "examples" / "complete.json")
    doc.update(album_id="A006", issue=6)
    return doc


def web(doc, sid, url):
    source = next(s for s in doc["sources"] if s["id"] == sid)
    source.update(kind="web", ref=url)


class Evidence(unittest.TestCase):
    def test_pr_label_escapes_are_independent_of_page_text(self):
        doc = example()
        doc["sources"].append(dict(doc["sources"][0], id="S_1", kind="web",
                                   ref="https://example.org/source"))
        doc["album"]["basis"][0]["refs"].append("S_1")
        self.assertIn("[S&#95;1 · example.org]", album_pr.description(6, [doc], 0))

    def test_only_cited_material(self):
        doc = example()
        web(doc, "A", "https://example.org/unused")
        web(doc, "B", "https://example.org/common")
        web(doc, "C", "https://example.org/common")
        doc["sources"].append(dict(doc["sources"][0], id="X", ref="https://example.org/gap"))
        doc["tracks"][0]["gaps"][0]["refs"] = ["X"]
        require_valid(doc, strict=True)
        body = album_pr.description(6, [doc], 1)
        self.assertEqual(body.count("https://example.org/common"), 1)
        self.assertIn("B, C · example.org", body)
        self.assertIn("商品名", body)
        self.assertIn("歌唱", body)
        self.assertIn("作曲", body)
        self.assertNotIn("/unused", body)
        self.assertNotIn("/gap", body)
        self.assertNotIn(doc["sources"][1]["finding"], body)
        self.assertIn("Closes #6", body)

    def test_public_notes_links_and_positions(self):
        doc = example()
        web(doc, "A", "https://example.org/notes")
        doc["album"]["links"] = [dict(label="商品", url="https://example.org/store", refs=["A"])]
        doc["tracks"] = [dict(doc["tracks"][0], disc=d, position=p,
                              notes=[dict(text="note", refs=["A"])])
                         for d, p in [(1, 1), (1, 2), (1, 4), (2, 1)]]
        body = album_pr.description(6, [doc], 0)
        self.assertIn("商品リンク", body)
        self.assertIn("Disc 1 ・ 01–02, 04　注記", body)
        self.assertIn("Disc 2 ・ 01　注記", body)
        self.assertNotIn("/store", body)

    def test_same_ids_do_not_cross_products(self):
        a, b = example(), example()
        b["album_id"] = "A006-2"
        web(a, "B", "https://example.org/one")
        web(b, "B", "https://example.org/two")
        first, second, _ = album_pr.description(6, [a, b], 0).split("</details>")
        self.assertIn("/one", first)
        self.assertNotIn("/two", first)
        self.assertIn("/two", second)
        self.assertNotIn("/one", second)

    def test_repo_links_are_pinned(self):
        doc = example()
        doc["sources"][1].update(kind="repo", ref="docs/2026/音源.md#L12")
        with patch.dict(os.environ, GITHUB_REPOSITORY="owner/project", GITHUB_SHA="a" * 40):
            body = album_pr.description(6, [doc], 0)
            self.assertIn("https://github.com/owner/project/blob/" + "a" * 40
                          + "/docs/2026/%E9%9F%B3%E6%BA%90.md#L12", body)
            for bad in ["../secret", "/etc/passwd", ".git/config", "nonexistent.md"]:
                self.assertIsNone(pr_sources.destination(dict(kind="repo", ref=bad)))

    def test_unsafe_and_local_references(self):
        doc = example()
        original = album_pr.description(6, [doc], 0)
        self.assertNotIn("<details>", original)
        for bad in ["file:///tmp/secret", "javascript:alert(1)", "https://bad.example/a\n@user",
                    "https://secret@bad.example/", "https://example.org:invalid/",
                    "https://docs.google.com/spreadsheets/d/private", "https://[oops",
                    "https://example.org/a?X-Amz-Signature=secret", "https://example.org/?token=x"]:
            web(doc, "B", bad)
            self.assertEqual(album_pr.description(6, [doc], 0), original)

    def test_markdown_and_body_budget(self):
        doc = example()
        web(doc, "B", "https://example.org/a)|[x](y?x=1&v=2#part")
        web(doc, "C", "https://example.org/" + "x" * 60000)
        body = album_pr.description(6, [doc], 0)
        self.assertIn("a%29%7C%5Bx%5D%28y?x=1&v=2#part", body)
        self.assertIn("1 件を省略", body)
        self.assertLessEqual(len(body), pr_sources.BODY_BUDGET)
        self.assertEqual(body.count("<details>"), body.count("</details>"))
