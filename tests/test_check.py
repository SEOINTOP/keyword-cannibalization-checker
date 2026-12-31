import csv
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_cannibalization as c

S = "https://example.com"


def csv_file(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
    f.write(text)
    f.close()
    return f.name


def page(path, text="", type="landing", status="ok", lang=""):
    return dict(url=S + path, status=status, type=type, lang=lang, title=path, text=text)


class Queries(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual([c.number(x) for x in ("1,234", "1 234", "12.5", "", "7")], [1234, 1234, 12.5, 0, 7])

    def test_reads_semicolon_and_skips_brand(self):
        d = c.read_queries(csv_file(f"Query;Page;Clicks;Impressions\nred mug;{S}/a#x;1;20\nred mug;{S}/a;1;5\nacme mug;{S}/a;1;5\n"), ["acme"])
        self.assertEqual(dict(d), {"red mug": {S + "/a": [2, 25]}})

    def test_plain_export_is_refused(self):
        with self.assertRaises(SystemExit):
            c.read_queries(csv_file("Top queries,Clicks,Impressions\nred mug,1,2\n"))

    def test_pairs(self):
        d = {f"q{i}": {S + "/a": [0, 50], S + "/b": [0, 40], S + "/zh/a": [0, 50], S + "/small": [0, 3]} for i in range(3)}
        d["site:example.com"] = {S + "/x": [0, 50], S + "/y": [0, 50]}
        pairs, steps = c.find_pairs(d)
        self.assertEqual(list(pairs), [(S + "/a", S + "/b")])
        self.assertEqual([n for _, n in steps], [6, 1, 1])


class Hints(unittest.TestCase):
    def test_every_hint(self):
        a, b, art, sub = page("/a"), page("/b"), page("/blog/a", type="article"), page("/a/sub")
        self.assertEqual(c.hint(a, b, .95, .9, .88)[0], "merge")
        self.assertEqual(c.hint(a, art, .95, .9, .88)[0], "separate")
        self.assertEqual(c.hint(a, b, .95, .3, .88)[0], "manual")
        self.assertEqual(c.hint(a, sub, .95, .9, .88)[0], "manual")
        self.assertEqual(c.hint(a, b, None, .9, .88)[0], "manual")
        self.assertEqual(c.hint(a, b, .5, .9, .88)[0], "keep")
        self.assertEqual(c.hint(art, art, .5, .9, .88)[0], "manual")

    def test_check_drops_redirects_and_languages(self):
        text = "word " * 200
        pages = {p["url"]: p for p in (page("/a", text), page("/b", text), page("/old", status="301"), page("/c", text, lang="pl"), page("/d", text, lang="uk"))}
        data = {f"q{i}": {u: [1, 50] for u in pages} for i in range(3)}
        pairs = {(S + "/a", S + "/b"): list(data), (S + "/a", S + "/old"): list(data), (S + "/c", S + "/d"): list(data)}
        rows, closed = c.check(data, pairs, pages, lambda x: np.ones((len(x), 4)) / 2)
        self.assertEqual([(r["a"], r["b"], r["kind"]) for r in rows], [(S + "/a", S + "/b", "merge")])
        self.assertEqual(len(closed), 1)


class Report(unittest.TestCase):
    def test_escapes(self):
        r = dict(kind="keep", why="x", a=S + "/a", b=S + "/b", title_a="<script>", title_b="", similarity=None, share=.5,
                 queries=["=1+1"], impressions=1, clicks_a=0, clicks_b=0)
        out = os.path.join(tempfile.mkdtemp(), "r")
        c.write_html(out + ".html", [r], [], [], [])
        c.write_csv(out + ".csv", [r])
        with open(out + ".html", encoding="utf-8") as f:
            self.assertNotIn("<script>", f.read())
        with open(out + ".csv", encoding="utf-8-sig") as f:
            self.assertEqual(list(csv.reader(f, delimiter=";"))[1][-1], "'=1+1")


if __name__ == "__main__":
    unittest.main()
