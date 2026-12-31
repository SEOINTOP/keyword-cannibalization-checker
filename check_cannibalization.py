"""Keyword cannibalization checker for Google Search Console data.

Finds pages of one site that share search queries, drops the pairs that are not
a problem (other language, redirects, noindex, tiny overlap), compares the
meaning of the texts on your own computer and gives a hint for every pair.
"""
import argparse
import csv
import html
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from urllib.parse import urljoin, urlsplit

UA = {"User-Agent": "Mozilla/5.0 (keyword-cannibalization-checker)"}
ARTICLES = "/blog/,/news/,/article,/guide,/publications/,/statti/,/stati/"
COLUMNS = {
    "query": ("query", "queries", "top queries", "запрос", "запит", "search query"),
    "page": ("page", "pages", "url", "landing page", "address", "страница", "сторінка"),
    "clicks": ("clicks", "url clicks", "клики", "кліки"),
    "impressions": ("impressions", "показы", "покази"),
}
THIN = 600  # characters of own text; below this the meaning cannot be compared
HINTS = {
    "merge": "Open first: merge or make different",
    "separate": "Separate the intents",
    "manual": "Check by hand",
    "keep": "Keep both",
}


# ---------- Search Console data ----------

def number(x):
    x = re.sub(r"[\s\u00a0]", "", str(x or "0"))
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", x):  # 1,234 or 1.234
        x = re.sub(r"[.,]", "", x)
    return float(x.replace(",", ".") or 0)


def read_queries(path, brand=()):
    """CSV with query and page on the same row -> {query: {page: [clicks, impressions]}}"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        head = f.readline()
        f.seek(0)
        rows = csv.reader(f, delimiter=max(",;\t", key=head.count))
        names = [c.strip().lower() for c in next(rows, [])]
        col = {k: next((names.index(n) for n in v if n in names), None) for k, v in COLUMNS.items()}
        missing = [k for k, i in col.items() if i is None]
        if missing:
            raise SystemExit(f"{path}: no column {', '.join(missing)}. The file needs query, page, clicks and "
                             "impressions on the same row. The Export button in Search Console does not give this, see README.")
        data = defaultdict(dict)
        for r in rows:
            if len(r) <= max(col.values()):
                continue
            q, page = r[col["query"]].strip(), r[col["page"]].strip().split("#")[0]
            if not page.startswith(("http://", "https://")) or any(b in q.lower() for b in brand):
                continue
            cell = data[q].setdefault(page, [0, 0])
            cell[0] += number(r[col["clicks"]])
            cell[1] += number(r[col["impressions"]])
    return data


def path_lang(url):
    m = re.match(r"/([a-z]{2})(-[a-z]{2,4})?(/|$)", urlsplit(url).path.lower())
    return m[1] if m else ""


def find_pairs(data, min_impressions=10, min_share=0.2, min_queries=3):
    """-> pairs {(a, b): [query]}, and how many pairs were left after each step"""
    any_shared, strong = set(), defaultdict(list)
    for q, pages in data.items():
        if "site:" in q:  # checks by the site owner, not real searches
            continue
        any_shared.update(combinations(sorted(pages), 2))
        total = sum(i for _, i in pages.values())
        big = [p for p in sorted(pages) if pages[p][1] >= min_impressions and pages[p][1] >= min_share * total]
        for a, b in combinations(big, 2):
            if path_lang(a) == path_lang(b):
                strong[a, b].append(q)
    pairs = {k: v for k, v in strong.items() if len(v) >= min_queries}
    return pairs, [("share at least one query", len(any_shared)),
                   ("same language, both pages visible for the query", len(strong)),
                   (f"{min_queries}+ such queries", len(pairs))]


# ---------- pages ----------

def is_article(url, soup=None, patterns=ARTICLES.split(",")):
    if any(p and p in urlsplit(url).path.lower() for p in patterns):
        return True
    if soup is not None:
        for s in soup.find_all("script", type="application/ld+json"):
            if re.search(r'"@type"\s*:\s*\[?\s*"(Article|BlogPosting|NewsArticle|TechArticle|HowTo)"', s.get_text()):
                return True
    return False


def read_page(url, patterns=ARTICLES.split(",")):
    import requests
    from bs4 import BeautifulSoup

    page = dict(url=url, status="ok", type="article" if is_article(url, None, patterns) else "landing", lang="", title="", text="")
    for encoding in ("gzip, deflate", "identity"):  # some servers send broken compressed pages
        try:
            r = requests.get(url, headers={**UA, "Accept-Encoding": encoding}, timeout=15, allow_redirects=False)
            break
        except requests.exceptions.ConnectTimeout:
            return dict(page, status="error ConnectTimeout")
        except requests.RequestException as e:
            error = type(e).__name__
    else:
        return dict(page, status="error " + error)
    if r.status_code != 200:
        return dict(page, status=str(r.status_code))
    s = BeautifulSoup(r.content, "html.parser")
    robots = " ".join(m.get("content", "") for m in s.find_all("meta", attrs={"name": re.compile("^(robots|googlebot)$", re.I)}))
    canonical = s.find("link", rel="canonical", href=True)
    if "noindex" in (robots + r.headers.get("X-Robots-Tag", "")).lower():
        page["status"] = "noindex"
    elif canonical and urljoin(url, canonical["href"]).split("#")[0].rstrip("/") != url.rstrip("/"):
        page["status"] = "canonical to another page"
    page["type"] = "article" if is_article(url, s, patterns) else "landing"
    page["lang"] = ((s.html.get("lang") if s.html else "") or "").lower()[:2]
    page["title"] = " ".join(s.title.get_text(" ").split()) if s.title else ""
    for x in s(["script", "style", "nav", "header", "footer", "form", "noscript", "svg"]):
        x.decompose()
    blocks = s.find_all(["p", "li", "h2", "h3", "td"])
    if sum(len(b.get_text(strip=True)) for b in blocks) < THIN:
        # page builders often keep text in plain div blocks: take the innermost ones
        blocks += [d for d in s.find_all("div") if not d.find(["div", "p", "li", "table"])]
    texts = [" ".join(b.get_text(" ").split()) for b in blocks]
    page["text"] = "\n".join(dict.fromkeys(t for t in texts if len(t) > 30))
    return page


def load_pages(path):
    csv.field_size_limit(10_000_000)
    with open(path, encoding="utf-8-sig", newline="") as f:
        out = {}
        for r in csv.DictReader(f):
            u = r["url"]
            out[u] = dict(url=u, status=r.get("status") or "ok", lang=r.get("lang") or "", title=r.get("title") or "",
                          type=r.get("type") or ("article" if is_article(u) else "landing"), text=r.get("text") or "")
        return out


def save_pages(path, pages):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ["url", "status", "type", "lang", "title", "text"])
        w.writeheader()
        w.writerows(pages.values())


def drop_repeated(pages):
    """Remove blocks that repeat on many pages (menus, banners). -> {url: own text}"""
    lines = {u: [x for x in p["text"].split("\n") if x] for u, p in pages.items()}
    seen = Counter(x for v in lines.values() for x in set(v))
    limit = max(3, 0.12 * len(pages))
    return {u: " ".join(x for x in v if seen[x] <= limit) for u, v in lines.items()}


# ---------- meaning ----------

def load_model(name, threads):
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(threads)
    model = SentenceTransformer(name)
    model.max_seq_length = min(model.max_seq_length or 512, 512)
    return lambda x: model.encode(x, batch_size=8, normalize_embeddings=True, show_progress_bar=len(x) > 50)


def page_vectors(pages, texts, encode):
    """One vector per page: the average of its parts, 1 500 characters each."""
    import numpy as np

    parts, owner, urls = [], [], [u for u in texts if len(texts[u]) >= THIN]
    for i, u in enumerate(urls):
        t = texts[u][:18000]
        for j in range(0, len(t), 1500):
            parts.append(pages[u]["title"] + ". " + t[j:j + 1500])
            owner.append(i)
    if not parts:
        return {}
    E, owner = np.asarray(encode(parts)), np.array(owner)
    out = {}
    for i, u in enumerate(urls):
        v = E[owner == i].mean(0)
        out[u] = v / np.linalg.norm(v)
    return out


def hint(a, b, similarity, share, limit):
    """-> (kind, reason). a and b are pages, share is the larger share of common impressions."""
    if similarity is None:
        return "manual", "too little text on one of the pages to compare the meaning"
    if similarity < limit and share >= 0.85 and a["type"] == b["type"] == "article":
        return "manual", "two articles with nearly the same queries, although the texts differ"
    if similarity < limit:
        return "keep", "the pages share queries but are about different things"
    pa, pb = (urlsplit(x["url"]).path.rstrip("/") + "/" for x in (a, b))
    if a["type"] != b["type"]:
        return "separate", "same topic, but one page is an article and the other is a landing page"
    if pa.startswith(pb) or pb.startswith(pa):
        return "manual", "similar texts of a section and its own subpage"
    if share < 0.6:
        return "manual", "similar texts, but most queries are different"
    return "merge", "same type of page, similar text, mostly the same queries"


def check(data, pairs, pages, encode, limit=0.88):
    """-> rows for the report, and pairs that need no work because a page is already closed or redirected"""
    totals = defaultdict(lambda: [0, 0])
    by_page = defaultdict(set)
    for q, v in data.items():
        for p, (c, i) in v.items():
            totals[p][0] += c
            totals[p][1] += i
            by_page[p].add(q)
    live, closed = [], []
    for (a, b), queries in pairs.items():
        pa, pb = pages[a], pages[b]
        if pa["status"] != "ok" or pb["status"] != "ok":
            closed.append((a, pa["status"], b, pb["status"]))
        elif not (pa["lang"] and pb["lang"] and pa["lang"] != pb["lang"]):
            live.append((a, b, queries))
    used = {u: pages[u] for a, b, _ in live for u in (a, b)}
    vectors = page_vectors(used, drop_repeated(used), encode) if used else {}
    rows = []
    for a, b, queries in live:
        common = by_page[a] & by_page[b]
        shares = [sum(data[q][p][1] for q in common) / max(totals[p][1], 1) for p in (a, b)]
        sim = float(vectors[a] @ vectors[b]) if a in vectors and b in vectors else None
        kind, why = hint(pages[a], pages[b], sim, max(shares), limit)
        a, b = sorted((a, b), key=lambda p: (-totals[p][0], -totals[p][1]))  # the stronger page first
        queries = sorted(queries, key=lambda q: -(data[q][a][1] + data[q][b][1]))
        rows.append(dict(kind=kind, why=why, a=a, b=b, title_a=pages[a]["title"], title_b=pages[b]["title"], similarity=sim,
                         share=max(shares), queries=queries, impressions=sum(data[q][p][1] for q in queries for p in (a, b)),
                         clicks_a=totals[a][0], clicks_b=totals[b][0]))
    order = list(HINTS)
    rows.sort(key=lambda r: (order.index(r["kind"]), -r["impressions"]))
    return rows, closed


def similar_without_queries(urls, pages, pairs, encode, limit):
    """Pages with nearly the same meaning that do not meet in Search Console data."""
    ok = {u: pages[u] for u in urls if pages[u]["status"] == "ok"}
    vectors = page_vectors(ok, drop_repeated(ok), encode)
    out = []
    for a, b in combinations(sorted(vectors), 2):
        same = path_lang(a) == path_lang(b) and ok[a]["type"] == ok[b]["type"]
        s = float(vectors[a] @ vectors[b])
        if same and s >= limit and (a, b) not in pairs:
            out.append((s, a, b))
    return sorted(out, reverse=True)


# ---------- report ----------

def cell(x):
    """Spreadsheets run cells that start with = + - @ as formulas"""
    x = str(x)
    return "'" + x if x[:1] in "=+-@\t" else x


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["hint", "reason", "stronger page", "weaker page", "similarity", "common queries share",
                    "queries", "impressions", "clicks stronger", "clicks weaker", "examples"])
        for r in rows:
            w.writerow([HINTS[r["kind"]], r["why"], r["a"], r["b"], "" if r["similarity"] is None else f"{r['similarity']:.2f}",
                        f"{r['share']:.0%}", len(r["queries"]), int(r["impressions"]), int(r["clicks_a"]), int(r["clicks_b"]),
                        cell(", ".join(r["queries"][:10]))])


CSS = """body{font:16px/1.5 system-ui,sans-serif;max-width:1080px;margin:2rem auto;padding:0 1rem;color:#1c2430;background:#fff}
h1{font-size:1.7rem;margin-bottom:.3rem}h2{margin-top:2.2rem;font-size:1.25rem}table{border-collapse:collapse;width:100%}
td,th{text-align:left;padding:.45rem .6rem;border-bottom:1px solid #dde2e8;vertical-align:top}.n{text-align:right;white-space:nowrap}
.pair{border:1px solid #dde2e8;border-left:6px solid var(--c);border-radius:6px;padding:.8rem 1rem;margin:.8rem 0;break-inside:avoid}
.pair a{color:#0b57a4;word-break:break-all}.why{font-weight:600}.meta,.t{color:#556070;font-size:.92rem}.q{margin-top:.4rem}"""
COLOR = dict(merge="#c0392b", separate="#d08700", manual="#5b6b7f", keep="#2e8b57")


def write_html(path, rows, closed, steps, extra):
    e = html.escape
    link = lambda u: f'<a href="{e(u, True)}">{e(u)}</a>'
    o = ['<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
         f"<title>Keyword cannibalization report</title><style>{CSS}</style><h1>Keyword cannibalization report</h1>",
         "<p>Hints are a list to review, not instructions. Open both pages before you change anything.</p><table>"]
    o += [f'<tr><td>{e(t)}</td><td class="n">{n:,}</td></tr>' for t, n in steps]
    o.append("</table>")
    for kind, name in HINTS.items():
        part = [r for r in rows if r["kind"] == kind]
        if not part:
            continue
        o.append(f"<h2>{name}: {len(part)}</h2>")
        for r in part:
            sim = "not compared" if r["similarity"] is None else f"{r['similarity']:.2f}"
            o.append(f'<div class="pair" style="--c:{COLOR[kind]}"><div class="why">{e(r["why"][:1].upper() + r["why"][1:])}</div>'
                     f'<div>{link(r["a"])} <span class="t">{e(r["title_a"])} · {int(r["clicks_a"])} clicks</span></div>'
                     f'<div>{link(r["b"])} <span class="t">{e(r["title_b"])} · {int(r["clicks_b"])} clicks</span></div>'
                     f'<div class="meta">Similarity {sim} · common queries give up to {r["share"]:.0%} of a page\'s impressions · '
                     f'{len(r["queries"])} queries · {int(r["impressions"]):,} impressions</div>'
                     f'<div class="q">{e(", ".join(r["queries"][:6]))}</div></div>')
    if extra:
        o.append(f"<h2>Similar pages without common queries: {len(extra)}</h2><p>Search Console does not show them together. "
                 "One of the pages may have no impressions at all.</p><table>")
        o += [f'<tr><td class="n">{s:.2f}</td><td>{link(a)}</td><td>{link(b)}</td></tr>' for s, a, b in extra[:200]]
        o.append("</table>")
    if closed:
        o.append(f"<h2>Nothing to fix, one page is closed or did not open: {len(closed)}</h2><table>")
        o += [f"<tr><td>{link(a)}<br>{e(x)}</td><td>{link(b)}<br>{e(y)}</td></tr>" for a, x, b, y in closed]
        o.append("</table>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(o))


def sitemap_urls(url, depth=0):
    import requests

    try:
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        raise SystemExit(f"The sitemap did not open: {e}. Its address is usually in robots.txt.")
    found = [html.unescape(x.strip()) for x in re.findall(r"<loc>(.*?)</loc>", r.content.decode("utf-8", "replace"), re.S)]
    out = []
    for u in found:
        out += sitemap_urls(u, depth + 1) if u.split("?")[0].endswith(".xml") and depth < 3 else [u]
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("queries", help="CSV with query, page, clicks, impressions on the same row")
    a.add_argument("--brand", default="", help="skip queries with these words, comma separated")
    a.add_argument("--min-queries", type=int, default=3, help="common queries needed for a pair (default 3)")
    a.add_argument("--min-impressions", type=int, default=10, help="impressions of each page for a query (default 10)")
    a.add_argument("--min-share", type=float, default=0.2, help="share of each page in the impressions of a query (default 0.2)")
    a.add_argument("--similarity", type=float, default=0.88, help="texts above this are the same topic (default 0.88, for bge-m3)")
    a.add_argument("--articles", default=ARTICLES, help="address parts that mean an article, comma separated")
    a.add_argument("--pages", help="CSV with url, title, text instead of opening the site")
    a.add_argument("--save-pages", help="save the opened pages, use the file with --pages next time")
    a.add_argument("--sitemap", help="also look for similar pages that have no common queries")
    a.add_argument("--only", default="", help="with --sitemap: only addresses with this text")
    a.add_argument("--limit", type=int, default=300, help="with --sitemap: at most N pages (default 300)")
    a.add_argument("--threads", type=int, default=4, help="processor threads (default 4)")
    a.add_argument("--model", default="BAAI/bge-m3")
    a.add_argument("--out", default="report", help="report name without extension")
    o = a.parse_args()

    data = read_queries(o.queries, [b.strip().lower() for b in o.brand.split(",") if b.strip()])
    pairs, steps = find_pairs(data, o.min_impressions, o.min_share, o.min_queries)
    for text, n in steps:
        print(f"{n:>8,}  {text}")
    if not pairs and not o.sitemap:
        raise SystemExit("No pairs left: pages of this site hardly compete. Try --min-queries 1 for a small site.")

    pages = load_pages(o.pages) if o.pages else {}
    extra_urls = [u for u in dict.fromkeys(sitemap_urls(o.sitemap)) if o.only in u][: o.limit] if o.sitemap else []
    if o.sitemap and not extra_urls:
        raise SystemExit(f"No address in the sitemap contains {o.only!r}. In Git Bash on Windows write --only blog/ without the first slash.")
    need = [u for u in dict.fromkeys([u for k in pairs for u in k] + extra_urls) if u not in pages]
    if need and o.pages:
        print(f"{len(need)} pages are not in {o.pages}, they are marked as not opened")
        pages.update({u: dict(url=u, status="not in the pages file", type="landing", lang="", title="", text="") for u in need})
    elif need:
        print(f"Opening {len(need)} pages...")
        patterns = [x.strip().lower() for x in o.articles.split(",") if x.strip()]
        with ThreadPoolExecutor(3) as ex:
            pages.update((p["url"], p) for p in ex.map(lambda u: read_page(u, patterns), need))
    if o.save_pages:
        save_pages(o.save_pages, pages)

    encode = load_model(o.model, o.threads)
    rows, closed = check(data, pairs, pages, encode, o.similarity)
    extra = similar_without_queries(extra_urls, pages, pairs, encode, o.similarity) if extra_urls else []
    steps.append(("both pages open and not redirected", len(rows)))
    steps += [(HINTS[k].lower(), sum(r["kind"] == k for r in rows)) for k in HINTS]
    for text, n in steps[3:]:
        print(f"{n:>8,}  {text}")
    write_csv(o.out + ".csv", rows)
    write_html(o.out + ".html", rows, closed, steps, extra)
    print("Report ->", o.out + ".html,", o.out + ".csv")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
