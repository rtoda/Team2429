# Gear2429's built-in catalogs

Three catalog files live in `gear_web/seed/`. The app loads each one once per database, and again when the mentor presses
**Settings → Catalog → Load the built-in catalog**. Loading adds missing parts and fills empty fields. It never changes a part's name
or a price already in the database.

| File | What | Built by |
|---|---|---|
| `catalog_bcg.json` | WCP + REV belts, chain and gears, hand-checked (2026-11-03) | (by hand, from the vendors' pages) |
| `catalog_ttb_am.json` | ThriftyBot + AndyMark belts, chain and gears (2026-11-05) | `build_ttb_am.py` |
| `catalog_vendors.json` | **every product** of WCP, REV, AndyMark, ThriftyBot, goBILDA and VEX | `build_all.py` (below) |

`catalog_vendors.json` is not in the folder until someone builds it. Until then, the app starts without it. Once it is
there, it loads by itself on the next start.

## Building the every-product catalog

Run these on a laptop (Git Bash), from this folder, into a scratch folder (here `vendors/`). Each store is read politely, one page at a
time, and every script can be stopped and started again.

```
mkdir -p vendors
python fetch_shop.py https://wcproducts.com            vendors/wcp.json   # Shopify feed, 250 products a page: minutes
python fetch_shop.py https://www.andymark.com          vendors/am.json
python fetch_shop.py https://www.thethriftybot.com     vendors/ttb.json
python fetch_bigcommerce.py https://www.revrobotics.com vendors/rev.jsonl --delay 4 --refresh   # ~400 pages: ~45 min
python fetch_bigcommerce.py https://www.gobilda.com     vendors/gobilda.jsonl --delay 10 # ~2,400 pages: ~7 h (overnight)
python fetch_vex.py vendors/vex.jsonl --delay 3                                    # ~290 pages: ~15 min
python build_all.py vendors ../../gear_web/seed/catalog_vendors.json
```

- **Rate limits:** a store that answers 429 is waited out for as long as it says (`Retry-After`). If WCP's or AndyMark's feed keeps
  answering 429, try again later or from another network. goBILDA's robots.txt asks for 10 s between pages, hence `--delay 10`.
- **WCP refuses scripts but not browsers** (429 to `fetch_shop.py` from the school network on 2026-11-08 and 11-09, while Chrome got
  the feed). Then save the pages from a browser instead: open `https://wcproducts.com/products.json?limit=250&page=1`, Ctrl+S as
  `vendors/wcp_p1.json`, then `page=2` as `wcp_p2.json`, and so on until a page shows `{"products":[]}`. `build_all.py` reads every
  `wcp*.json` in the folder. Products WCP tags `IGNORE` ("This Page is for Reference Only") lose to a real product page with the
  same part number.
- **A refusal (403) stops the script.** VEX refused requests from the school network on 2026-11-08 after a few pages; pages already read are kept, so run it again another day or from another network.
- **VEX:** VEX V5 / IQ parts only. VEXpro's FRC parts (217-xxxx) are still in VEX's sitemap, but their pages are gone (404).
- **Trial run:** `--limit 20` on `fetch_bigcommerce.py` reads only 20 pages.
- **Resuming:** running `fetch_bigcommerce.py` again skips the pages it already has.
- **What `build_all.py` keeps:** one part per option for the Shopify stores (a gear in 14 to 84 teeth is 14 parts, each with its own
  part number and price), and one part per product page for REV and goBILDA.
- **REV options are parts too.** REV names each option's part number in the option's label on the product page ("MAXTube - 2x1 -
  1/8in Wall - MAX Pattern - 23-Pos (47in) (REV-21-3580)"), so each option becomes its own part with that number and name. An
  option's own price is only served through `remote.php`, which robots.txt rules out, so a product whose options cost different
  amounts gets price 0 (fill it in from the order). A product whose options name no part number gets a page ID instead, such as
  `REV options: shaft-collars`; its link opens the product page, where the option is picked. When a rebuilt catalog lists a product
  by option, the app drops its old page-ID entry on the next start, unless the team has used it (stock, a robot, an order...).
- **Refreshing:** `fetch_bigcommerce.py ... --refresh` reads every page again (the old file is kept as `.old`), to pick up new
  products, prices and options. The Shopify feeds are always read whole.
- **What it leaves out:** clothing, gift cards, stickers, and field and game elements (AndyMark's per-season game and field sections,
  perimeters, field kits). AndyMark's configurators ("custom lengths", "Bundles Builder") are one part each, not one per combination.
- **Where parts go:** belts, chain and gears are filed in WCP's tree with pitch, teeth, width and bore read from the name
  (`catalog_lib.py`). Everything else goes into the app's other top categories by the rules `EARLY` / `LATE` in `build_all.py`.
  The first rule that matches wins.
- **A type split out later** (HXL Bore Gears from Round Bore Gears, 2026-11): add it to `CATEGORY_TREE` and to `REFILED` in
  `gear_web/store.py`, so catalog parts still filed under the old type move on the next start.
- **Improving the rules:** the build prints how many parts went where, and a sample of the ones that landed in *Other Parts*. Add or
  adjust a rule, then run `build_all.py` again; it does not download anything.

Then copy the app to the server as usual and restart it. On the restart the app notices that a catalog file changed and loads
it again (adding the new parts, filling empty fields), so nobody has to press **Load the built-in catalog**.

## Refreshing the ThriftyBot + AndyMark belt and gear catalog

```
python fetch_shop.py https://www.andymark.com am.json
python fetch_shop.py https://www.thethriftybot.com ttb.json
python build_ttb_am.py . ../../gear_web/seed/catalog_ttb_am.json
```

It keeps AndyMark's Gears, Sprockets, Chain, Pulleys and Belts product types, and ThriftyBot's pulleys, sprockets, pinions, belts and
chain. It skips AndyMark's "Ships from Sydney" copies.
