"""Read VEX Robotics' products (vexrobotics.com, a Magento store) for Gear2429's catalog, politely and resumably.

    python fetch_vex.py vex.jsonl --delay 3

Reads the store's sitemap, then each product page (vexrobotics.com/<part number>.html, /parts/...) once, one every --delay seconds,
appending one line per page to the .jsonl file: part number, name, price, category path, address.  Pages already in the file are
skipped, so it carries on after a stop.  It never asks for an address with a "?" in it, which VEX's robots.txt rules out.

VEXpro's FRC parts (217-xxxx: VersaPlanetary, VersaFrame...) are still listed in VEX's sitemap but their pages answer 404: VEX no
longer sells them there, so they are recorded as gone and left out.  A grouped page (one page, several part numbers in a table) gives
one part per row.
"""
import argparse
import html
import json
import re
import time
import urllib.error
from pathlib import Path

from fetch_bigcommerce import get

SITEMAP = "https://www.vexrobotics.com/media/sitemap/vexrobotics_sitemap.xml"


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def parse(url: str, page: str) -> list[dict]:
    """The parts on one page: [] for a page that is not a product (a category or an article)."""
    sku = re.search(r'<div class="product attribute sku">.*?<div class="value"[^>]*>(.*?)</div>', page, re.S)
    h1 = re.search(r'<h1 class="page-title"[^>]*>(.*?)</h1>', page, re.S)
    if not h1:
        return []
    name = clean(h1.group(1))
    # VEX product pages have no breadcrumbs; "Works with VEX V5 / VEX IQ" says which line a part belongs to
    box = re.search(r'product attribute product-line-indicators.*?</ul>', page, re.S)          # this product's box, not the site menu
    crumbs = list(dict.fromkeys(html.unescape(x) for x in re.findall(r'data-product-line="([^"]+)"', box.group(0)))) if box else []
    rows = []
    # a grouped product: a table of part number / name / price rows
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', page, re.S):
        s = re.search(r'\b(\d{3}-\d{4}(?:-\d{1,4})?)\b', clean(tr))
        p = re.search(r'data-price-amount="([\d.]+)"', tr)
        n = re.search(r'<strong class="product-item-name"[^>]*>(.*?)</strong>', tr, re.S)
        if s and p:
            rows.append({"url": url, "sku": s.group(1), "name": clean(n.group(1)) if n else f"{name} ({s.group(1)})",
                         "price": float(p.group(1)), "crumbs": crumbs})
    if rows:
        return rows
    from_url = re.search(r"/(\d{3}-\d{4}(?:-\d{1,4})?)\.html$", url)       # a kit page has no SKU box; its address is its number
    number = clean(sku.group(1)) if sku else (from_url.group(1) if from_url else "")
    if not number:
        return []
    price = re.search(r'class="product-info-price".*?data-price-amount="([\d.]+)"', page, re.S)
    value = float(price.group(1)) if price else None
    return [{"url": url, "sku": number, "name": name, "price": value or None, "crumbs": crumbs}]   # $0 = priced by option: unknown


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out"); ap.add_argument("--delay", type=float, default=3.0); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    out = Path(a.out)
    done = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(line)["url"])
            except (ValueError, KeyError):
                pass
    xml = get(SITEMAP)
    urls = [html.unescape(u) for u in re.findall(r"<loc>([^<]+)</loc>", xml)]
    urls = [u for u in dict.fromkeys(urls) if "?" not in u and (u.endswith(".html") or "/parts/" in u)]
    todo = [u for u in urls if u not in done]
    print(f"{len(urls)} product-like pages, {len(done)} already read, {len(todo)} to go (about {len(todo) * a.delay / 60:.0f} min)")
    with out.open("a", encoding="utf-8") as f:
        for n, u in enumerate(todo[:a.limit or None], 1):
            try:
                recs = parse(u, get(u)) or [{"url": u, "skip": "not a product page"}]
            except urllib.error.HTTPError as e:
                recs = [{"url": u, "error": e.code}]
            for r in recs:
                f.write(json.dumps(r) + "\n")
            f.flush()
            if n % 20 == 0 or n == len(todo):
                print(f"  {n}/{len(todo)}  {recs[0].get('sku', recs[0].get('error', ''))}  {recs[0].get('name', '')[:60]}")
            time.sleep(a.delay)


if __name__ == "__main__":
    main()
