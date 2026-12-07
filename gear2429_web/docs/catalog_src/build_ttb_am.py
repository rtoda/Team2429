"""ThriftyBot and AndyMark belts, chain and gears for Gear2429's catalog, from each store's public product feed (products.json).
Every option of a product (a gear in 14 to 84 teeth, say) is its own part with its own part number and price.

    python build_ttb_am.py <folder with ttb.json and am.json> <output catalog_ttb_am.json>
"""
import collections
import json
import re
import sys
from pathlib import Path

from catalog_lib import B, fields, opt_text, place

SRC, OUT = Path(sys.argv[1]), Path(sys.argv[2])

def rows(products, vendor, base, keep):
    for p in products:
        if not keep(p) or "sydney" in p["title"].lower():
            continue
        title = re.sub(r"\s*-\s*(Bore|Motor Pinion Type):.*$", "", p["title"]).strip()
        for v in p["variants"]:
            sku = (v.get("sku") or "").strip()
            if not sku or sku.upper().endswith("AUS"):
                continue
            # Shopify keeps only option1-3 on a variant; its title ("3/8 in Hex / 14 / No / Steel") has all of them
            vals = [x.strip() for x in (v.get("title") or "").split(" / ")]
            if len(vals) != len(p["options"]):
                vals = [v.get(f"option{i + 1}") or "" for i in range(len(p["options"]))]
            opts = [opt_text(o["name"], vals[i]) for i, o in enumerate(p["options"])]
            opts = [o for o in opts if o and o != "Default Title"]
            name = title + (f" ({', '.join(opts)})" if opts else "")
            f = fields(name)
            if not f["part"]:
                continue
            group, typ = place(name, f)
            yield {"vendor": vendor, "sku": sku, "name": name, "price": float(v.get("price") or 0), "url": f"{base}/products/{p['handle']}?variant={v['id']}",
                   "family": title, "section": p.get("product_type") or "", "major": B, "group": group, "type": typ, "kind": "part", **f}


am = json.loads((SRC / "am.json").read_text(encoding="utf-8"))
ttb = json.loads((SRC / "ttb.json").read_text(encoding="utf-8"))
out = list(rows(am, "AndyMark", "https://www.andymark.com", lambda p: p["product_type"] in ("Gears", "Sprockets", "Chain", "Pulleys", "Belts")))
out += list(rows(ttb, "ThriftyBot", "https://www.thethriftybot.com",
                 lambda p: re.search(r"Pulley|Sprocket|Pinion|\bBelt|\bChain\b", p["title"]) and not re.search(r"Gearbox|Swerve|Shirt", p["title"])))
seen, final = set(), []
for r in out:
    if r["sku"].lower() in seen:
        continue
    seen.add(r["sku"].lower())
    final.append(r)
json.dump({"source": "andymark.com (Gears, Sprockets, Chain, Pulleys, Belts) and thethriftybot.com (pulleys, sprockets, pinions, belts), "
                     "read 2026-11-05", "parts": final}, open(OUT, "w", encoding="utf-8"), indent=0)
print("parts", len(final), collections.Counter(r["vendor"] for r in final))
for k, v in sorted(collections.Counter((r["group"], r["type"]) for r in final).items()):
    print(f"  {v:4d}  {k[0]} > {k[1]}")
gp = [r for r in final if r["part"] in ("gear", "pulley", "sprocket")]
print("gears/pulleys/sprockets:", len(gp), "| no teeth:", sum(not r["teeth"] for r in gp), "| no bore:", sum(not r["bore"] for r in gp),
      "| no profile:", sum(not r["profile"] for r in gp))
for r in [x for x in gp if not x["bore"] or not x["teeth"]][:25]:
    print("   missing:", r["vendor"], r["sku"], r["name"], "| bore", r["bore"] or "-", "| teeth", r["teeth"])
