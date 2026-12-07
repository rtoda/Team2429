"""Read a BigCommerce store's products (REV Robotics, goBILDA) for Gear2429's catalog, politely and resumably.

    python fetch_bigcommerce.py https://www.revrobotics.com rev.jsonl --delay 3
    python fetch_bigcommerce.py https://www.gobilda.com gobilda.jsonl --delay 10

It reads the store's product sitemap (xmlsitemap.php?type=products), then each product page once, one every --delay seconds, and
appends what it found to the .jsonl file: one line per page with the part number, name, price, category path and address.  Run it
again after a stop and it carries on where it left off (pages already in the file are skipped).  It reads only the sitemap and the
product pages, never the paths the stores' robots.txt rule out (search, cart, remote.php...).  goBILDA's robots.txt asks for 10 s
between pages; a 429 answer waits as long as the store's Retry-After says.

A product with options (a sprocket in several tooth counts, a tube in several lengths) has one page.  REV names each option's part
number in the option's label on that page ("MAXTube - 2x1 - 1/8in Wall - MAX Pattern - 23-Pos (47in) (REV-21-3580)"), so those are
kept as `options` and become parts of their own.  An option's own price is only served through remote.php, which robots.txt rules
out, so the page's price range is kept instead (`price_max`).

    --refresh    read every page again (into a fresh file; the old one is kept as .old) to bring prices and options up to date
"""
import argparse
import html
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Gear2429 catalog builder; FRC team 2429 parts inventory)"


def get(url: str, tries: int = 6) -> str:
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            if e.code in (401, 403):                # refused, not "slow down": stop, never keep knocking
                raise SystemExit(f"{e.code} from {url}: the store is refusing these requests. Stopped. Pages read so far are "
                                 "kept; try again another day or from another network, and it carries on where it stopped.")
            wait = int(e.headers.get("Retry-After") or 0) or 30 * (k + 1)
            print(f"  {e.code} on {url}: waiting {wait} s")
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  {e} on {url}: waiting {20 * (k + 1)} s")
            time.sleep(20 * (k + 1))
    raise SystemExit(f"gave up on {url}")


def product_urls(base: str, delay: float) -> list[str]:
    """The product pages listed in the store's sitemap.  The sitemap index (xmlsitemap.php) names the product sitemaps; use those
    links as given, and fall back to BigCommerce's usual ?type=products&page=N only if the index lists none."""
    try:
        index = get(f"{base}/xmlsitemap.php")
    except urllib.error.HTTPError:
        index = ""
    subs = [html.unescape(u) for u in re.findall(r"<loc>([^<]+)</loc>", index) if "product" in u.lower()]
    if subs:
        print(len(subs), "product sitemaps:", *subs[:3], "..." if len(subs) > 3 else "")
        urls = []
        for s in subs:
            time.sleep(delay)
            urls += [html.unescape(u) for u in re.findall(r"<loc>([^<]+)</loc>", get(s))]
        return list(dict.fromkeys(urls))
    urls, page = [], 1
    while True:
        xml = get(f"{base}/xmlsitemap.php?type=products&page={page}")
        got = [html.unescape(u) for u in re.findall(r"<loc>([^<]+)</loc>", xml)]
        if not got:
            break
        urls += got
        page += 1
        time.sleep(delay)
    return list(dict.fromkeys(urls))


def parse(url: str, page: str) -> dict:
    out = {"url": url}
    m = re.search(r"var BCData = (\{.*?\});\s*</script>", page, re.S)
    if m:
        try:
            pa = json.loads(m.group(1)).get("product_attributes") or {}
            out["sku"] = (pa.get("sku") or "").strip()
            price = (pa.get("price") or {}).get("without_tax") or (pa.get("price") or {}).get("with_tax") or {}
            out["price"] = price.get("value")
            out["purchasable"] = pa.get("purchasable")
        except ValueError:
            pass
    h1 = re.search(r'<h1[^>]*class="[^"]*productView-title[^"]*"[^>]*>(.*?)</h1>', page, re.S)
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    name = re.sub(r"<[^>]+>", "", h1.group(1)) if h1 else (title.group(1) if title else "")
    out["name"] = re.sub(r"\s+", " ", html.unescape(name)).strip()
    out["name"] = re.sub(r"\s+-\s+(REV Robotics|goBILDA®?)\s*$", "", out["name"])
    crumbs = []
    for ld in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
        try:
            d = json.loads(ld)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "BreadcrumbList":
            crumbs = [html.unescape(x["item"]["name"]) for x in d.get("itemListElement", []) if x.get("item", {}).get("name")]
    out["crumbs"] = [c for c in crumbs if c.lower() != "home"]
    rng = re.search(r'"price_range":\s*\{.*?"max":\s*\{"without_tax":\s*\{[^}]*"value":\s*([\d.]+)', page, re.S)
    if rng:
        out["price_max"] = float(rng.group(1))
    opts = []                                                # options whose label names a part number: "... (REV-21-3580)"
    for value, label in re.findall(r'<label[^>]*data-product-attribute-value="(\d+)"[^>]*>(.*?)</label>', page, re.S):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", label))).strip()
        sku = r"([A-Z]{2,}[A-Z0-9]*-[A-Z0-9][A-Z0-9-]*)"
        m = re.match(rf"^(.*?)\s*\({sku}\)\s*(\[.*\])?$", text)                      # "MAXTube - 2x1 - ... (REV-21-3580)"
        name, num = (m.group(1), m.group(2)) if m else (None, None)
        m = None if num else re.match(rf"^\({sku}\)\s*(.*?)\s*(\[.*\])?$", text)      # "(REV-21-2860) MAX Pattern Plate - 1-Pos"
        if m:
            name, num = m.group(2), m.group(1)
        if num and name and num not in {o["sku"] for o in opts}:
            opts.append({"value": value, "name": name, "sku": num})
    if opts:
        out["options"] = opts
    if not out.get("sku"):                                   # older templates: the part number in the page's product facts
        m = re.search(r'data-product-sku[^>]*>\s*([^<\s][^<]*?)\s*<', page)
        out["sku"] = m.group(1).strip() if m else ""
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("base"); ap.add_argument("out")
    ap.add_argument("--delay", type=float, default=3.0, help="seconds between pages (goBILDA asks for 10)")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many new pages (a trial run)")
    ap.add_argument("--refresh", action="store_true", help="read every page again (the old file is kept as .old)")
    a = ap.parse_args()
    base, out = a.base.rstrip("/"), Path(a.out)
    if a.refresh and out.exists():
        out.replace(out.with_name(out.name + ".old"))
    done = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(line)["url"])
            except (ValueError, KeyError):
                pass
    urls = product_urls(base, a.delay)
    todo = [u for u in urls if u not in done]
    print(f"{len(urls)} product pages, {len(done)} already read, {len(todo)} to go (about {len(todo) * a.delay / 60:.0f} min)")
    with out.open("a", encoding="utf-8") as f:
        for n, u in enumerate(todo[:a.limit or None], 1):
            try:
                rec = parse(u, get(u))
            except urllib.error.HTTPError as e:                 # a 404: the product is gone since the sitemap was made
                rec = {"url": u, "error": e.code}
            f.write(json.dumps(rec) + "\n"); f.flush()
            if n % 25 == 0 or n == len(todo):
                print(f"  {n}/{len(todo)}  {rec.get('sku', '')}  {rec.get('name', '')[:60]}")
            time.sleep(a.delay)


if __name__ == "__main__":
    main()
