# Keyword cannibalization checker for Google Search Console

[Українською](README.uk.md) · [По-русски](README.ru.md)

A free Python script that finds pages of one site competing for the same queries, compares what the pages are about, and tells you which pairs to open first. The texts are compared on your own computer and are not sent to any AI service.

Most cannibalization scripts stop at "two pages share a query". On a real site that is thousands of pairs, and nearly all of them are fine. I ran this one on three months of Search Console data from 28 sites:

| Step | Pairs of pages |
|---|---:|
| Share at least one query | 114,424 |
| Same language, both pages visible for the query | 1,062 |
| Three or more such queries | 175 |
| Both pages open, no redirect, no noindex | 162 |
| **Same type of page, similar text, the same queries** | **20** |

![Keyword cannibalization report with hints for each pair of pages](example/report.png)

The report above is made from the invented shop in [`example`](example), not from a client's site.

## Quick start

```
pip install -r requirements.txt
python check_cannibalization.py example/queries.csv --pages example/pages.csv
```

This runs the example. For your own site you need one file:

```
python check_cannibalization.py queries.csv --brand "acme, akme"
```

The script opens only the pages from the pairs it found, three at a time. The result is `report.html` to read and `report.csv` for a spreadsheet. The first run downloads the model, more than 2 GB. An NVIDIA card makes the comparison faster, but it also works without one.

## How to get query and page data from Search Console

The Export button will not do: it puts queries and pages in separate tables, so you cannot see which page was shown for which query. The file needs `query`, `page`, `clicks` and `impressions` on the same row. Three ways to get it:

- **Looker Studio.** Connect Search Console, choose *URL Impression*, make a table with Query, Landing Page, Url Clicks and Impressions, export it as CSV.
- **Search Console API.** Ask for `dimensions: ["query", "page"]`, 25,000 rows per request, and save the answer as CSV.
- **BigQuery bulk export.** Group `searchdata_url_impression` by `query` and `url`, sum clicks and impressions.

Take the last three months. Commas, semicolons and tabs all work.

## What the hints mean

| Hint | When | What to do |
|---|---|---|
| **Open first: merge or make different** | same type of page, similar text, mostly the same queries | If the pages answer the same question, merge them and set a 301 redirect from the weaker one. If they are two real products or branches, make the difference clear in the title and text |
| **Separate the intents** | same topic, one page is an article, the other sells | Usually both stay. Give the article the questions and the landing page the buying queries, and link the article to it |
| **Check by hand** | too little text, a section and its subpage, or signals that disagree | Open both and decide |
| **Keep both** | shared queries, different topics | Nothing |

The stronger page, by clicks and then by impressions, is always listed first.

## When not to merge pages

Similar text is not the same as the same purpose. Two branches in one district, or a product in two flavours, look almost identical to a language model, and both pages are needed. The script cannot know that, so the first group contains such pairs too. Read both pages and check which one brings clicks before you redirect anything.

## Options

| Option | Meaning |
|---|---|
| `--brand "acme"` | skip queries with your brand, they show many pages and mean nothing |
| `--min-queries 3` | common queries needed for a pair, use 1 for a small site |
| `--min-impressions 10` | impressions each page needs for a query |
| `--min-share 0.2` | each page needs this share of the impressions of a query |
| `--similarity 0.88` | texts above this are the same topic; change it if you change the model |
| `--articles "/blog/,/news/"` | address parts that mean an article |
| `--pages pages.csv` | take `url`, `title`, `text` from a file instead of opening the site |
| `--save-pages pages.csv` | save the opened pages for the next run |
| `--sitemap URL` | also find similar pages that have no common queries, with `--only blog/` and `--limit 300` |
| `--model` | any sentence-transformers model, default `BAAI/bge-m3` (100+ languages) |

## Questions

**What is keyword cannibalization?** Two or more pages of one site answer the same search, so Google switches between them and neither gets the full weight. Sharing a query is not enough: a category and a product in it share queries on every healthy shop.

**Is my data private?** The Search Console file and the page texts stay on your computer. The script goes online to open the pages of your site and to download the model.

**Why is an old address in my data?** Search Console keeps it for the whole period after a redirect. The script checks every address and puts such pairs in a separate list, there is nothing to fix.

**Why are some pages "not compared"?** They have less than 600 characters of their own text, or the text is drawn by JavaScript, which the script does not run.

**Does it work for languages other than English?** Yes, bge-m3 is multilingual. Language versions of a page are not compared with each other.

## Tests

```
python -m unittest discover -s tests
```

## Author

Viktor Gavrykov, SEO specialist, [seo-in.top](https://seo-in.top/). See also [internal-link-finder](https://github.com/SEOINTOP/internal-link-finder), which finds places for internal links by meaning. MIT license.
