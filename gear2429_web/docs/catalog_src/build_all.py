"""Every product of WCP, REV Robotics, AndyMark, ThriftyBot, goBILDA and VEX, filed in Gear2429's tree, for gear_web/seed/catalog_vendors.json.

    python build_all.py <folder with the downloaded files> ../../gear_web/seed/catalog_vendors.json

Reads whichever of these are in the folder (see README.md for how to download them):
    wcp.json, am.json, ttb.json        each Shopify store's products.json pages (fetch_shop.py): one part per option
                                       (or pages saved from a browser: wcp_p1.json, wcp_p2.json... - see README.md)
    rev.jsonl, gobilda.jsonl           each BigCommerce store's product pages (fetch_bigcommerce.py): one part per page, or one per
                                       option when the page names the options' part numbers (REV's MAXTube lengths, say)
    vex.jsonl                          VEX's product pages (fetch_vex.py): one part per page, or per row of a grouped page

Each part is placed by its name, the store's product type and the store's own category path: belts, chain and gears go in WCP's
tree with their pitch, teeth and bore read from the name (catalog_lib.py); everything else into the other top categories by the rules in
EARLY / LATE below (first match wins).  Clothing, gift cards, field and game elements are left out.  It prints how many went where and a
sample of what ended up in "Other Parts", so the rules can be improved.
"""
import collections
import datetime
import json
import re
import sys
from pathlib import Path

from catalog_lib import B, fields, opt_text, place

STORES = [("wcp.json", "WCP", "https://wcproducts.com"), ("am.json", "AndyMark", "https://www.andymark.com"),
          ("ttb.json", "ThriftyBot", "https://www.thethriftybot.com")]
PAGES = [("rev.jsonl", "REV Robotics"), ("gobilda.jsonl", "goBILDA"), ("vex.jsonl", "VEX Robotics")]

SKIP = re.compile(r"gift ?card|t-?shirt|hoodie|sweatshirt|apparel|\bhat\b|beanie|sticker|lanyard|\bmug\b|poster|\bswag\b|game piece|"
                  r"field element|field perimeter|donation|\bsydney\b|merch|microfiber towel|plush|dry erase marker|keychain|wrist ?band|"
                  r"bottle opener|popsocket|season pass|\blicense\b|curriculum|guidebook|"
                  # a season's game and field (AndyMark files them by game: "FIRST® Tech Challenge 2026-2027 - BIOBUZZ™")
                  r"FIRST\W{0,3}(robotics competition|tech challenge)\W*(\d{4}|season)|\d{4} FIRST\W{0,3}robotics competition season|"
                  r"lego league|perimeter|diy field kit|competition table", re.I)
CONFIGURATOR = re.compile(r"custom lengths?|bundles builder", re.I)   # every combination is a "variant": one part, not hundreds
TOOLS = "Machines & Tools"
HW, ME, SS, WH, GB, OTHER = "Hardware & Fasteners", "Motors & Electronics", "Systems & Structure", "Wheels & Hubs", "Gearboxes", "Other Parts"
TOOL_WORDS = (r"\b(wrench(es)?|quality assurance set|screwdriver|hex key|allen key|driver bit|bit set|drill|taps?|tap set|deburr\w*|calipers?|pliers?|crimper|"
              r"crimping tool|rivet(er| gun| tool)|heat gun|soldering|multimeter|arbor press|vise|clamps?|saw|hacksaw|file set|"
              r"socket set|tool kit|toolbox|tool box|tools?|bits?|bit holder|bit-check|hex-plus|l-?keys?|zyklop|nut ?drivers?|"
              r"torque drivers?|cutters?)\b|chain (break|tool)|ratchet(?! & pawl| plate)")
# (pattern on "name | product type | category path", major, group, type).  First match wins, so the specific comes first.
# EARLY is tried before a name is read as a belt / chain / gear part (a "gear motor" or a "chain breaker tool" is not a gear), LATE after.
EARLY = [
    (r"reamer|end ?mill|grooving|collet|countersink|broach", TOOLS, "Tools", "Cutting Tools"),
    (r"xtool|laser (cutter|welder|engraver)|\b3d printer|bambu lab .*(combo|starter bundle)|automatic material system|cnc router|"
     r"\bomio\b|mist coolant|superpit|superstation|supercart", TOOLS, "Machines", "Machines & 3D Printers"),
    (TOOL_WORDS, TOOLS, "Tools", "Hand Tools"),
    (r"filament|\bpla\b|\bpetg\b|\babs\b|\btpu\b|ppa-cf|hotend|nozzle|anti-vibration feet|silicone sock|air filter|glue stick|bambu lab", HW,
     "Shop Supplies", "3D Printing Supplies"),
    (r"loctite|threadlocker|vibra-tite|epoxy|adhesive|grease|lubricant|cleaner|wipes|shop towels?", HW, "Shop Supplies",
     "Adhesives, Lubricants & Cleaning"),
    (r"safety glasses|gloves", HW, "Shop Supplies", "Safety"),
    (r"organizational bags?", HW, "Shop Supplies", "Bags & Storage"),
    (r"^(?!.*\b(mount|bracket|plate)s?\b).*(gear ?motor|yellow jacket)", ME, "Motors & Controllers", "Motors"),
    (r"gear ?rack|\brack\b", B, "Specialty Gears", "Gear Racks"),
    (r"swerve|\bmk[45]i?\b|maxswerve", WH, "Swerve", "Swerve Modules & Parts"),
    (r"gearbox|gear box|planetary|cartridge|toughbox|shifter|dog shift|speed reducer", GB, "Gearboxes", "Gearboxes & Parts"),
    (r"mecanum|omni ?wheel|omni-?directional", WH, "Wheels", "Omni & Mecanum Wheels"),
    (r"compliant|stealth wheel|flex wheel|sushi|intake wheel|roller wheel", WH, "Wheels", "Compliant & Intake Wheels"),
    (r"(?<!distribution )(?<!pneumatic )(?<!control )(?<!expansion )(?<!servo )(?<!usb )(?<!switching )\bhubs?\b", WH, "Hubs", "Hubs"),
    (r"wheel|\btread|caster|colson|performa", WH, "Wheels", "Traction Wheels & Tread"),
]
LATE = [
    (r"zip ?ties?|cable ties?|velcro|dual lock", HW, "Screws & Nuts", "Screws, Bolts & Ties"),
    (r"^#\d+-\d+ x |^m\d+ x |\b(bhcs|shcs|phcs|fhcs)\b", HW, "Screws & Nuts", "Screws, Bolts & Ties"),   # a screw, whatever it is for
    (r"(hex|spline\w*|key)\b.* to .*adapter", SS, "Shafts", "Shaft Adapters"),
    (r"snap ?rings?\b(?! groove)|e-clips?|retaining rings?|circlips?", HW, "Pins, Clips & Springs", "Snap Rings & Clips"),
    (r"shear pin|alignment pin|dowel|(?<!-)\bpins?\b|\b\d+mm key\b|machine keys?|woodruff key", HW, "Pins, Clips & Springs", "Pins & Keys"),
    (r"\bsprings?\b", HW, "Pins, Clips & Springs", "Springs"),
    (r"heat ?set insert|nut ?strip", HW, "Screws & Nuts", "Inserts & Nutstrips"),
    (r"rod end|cam follower|\bd ring|tie down|hardware (accessory )?bundle|grommet", HW, "Other Hardware", "Rod Ends, Cam Followers & Other"),
    (r"polycord|round belt|flat belting", B, "Belts & Pulleys", "Round Belts & Cord"),
    (r"surgical tubing", SS, "Kits & Mechanisms", "Mechanism Parts"),
    (r"^(?!.*\b(controller|spark|mount|bracket|plate|pinion|pulley|gear|spacer|cable|adapter)s?\b).*"
     r"(kraken|falcon 500|neo vortex|neo 550|\bneo\b|\bcim\b|minion)", ME, "Motors & Controllers", "Motors"),
    (r"spark ?max|spark ?flex|flex dock|talon|victor|motor controller|\besc\b|servo hub|servo power module|servo controller", ME,
     "Motors & Controllers", "Motor Controllers"),
    (r"encoder|sensor|limit switch|through ?bore|canandcoder|canandmag|cancoder|canandgyro|gyro|\bimu\b|navx|pigeon|limelight|camera|"
     r"beam ?break|potentiometer|\bmagnets?\b|time of flight|canrange|\bcandi\b|vision bundle|charuco|targeting light", ME, "Sensors & Vision", "Sensors & Encoders"),
    (r"battery|batteries|charger", ME, "Power", "Batteries & Chargers"),
    (r"power distribution|\bpd[hp]\b|breaker|\bfuse|voltage regulator|\bmpm\b|roborio|systemcore|control hub|expansion hub|pneumatic hub|"
     r"\bradio\b|vh-?109|om5p|power module|switch(ing)? hub|ethernet switch|main power|canivore|\bpoe\b|control bundle|power bundle|control & power|\bmxp\b|digit board|display", ME, "Power", "Control System & Power"),
    (r"robot brain|\bbrain\b|\bcontrollers?\b|joystick|gamepad", ME, "Power", "Control System & Power"),   # VEX brains, driver controllers
    (r"\bwire\b|wiring|cable|connector|terminal|powerpole|ferrule|heat ?shrink|\bjst\b|anderson|\bsb ?(50|120)\b|\bxt(30|60)\b|wago|ethernet|usb|"
     r"\bleads?\b|harness|pigtail|terminator|level converter", ME, "Wiring", "Wiring & Connectors"),
    (r"\bleds?\b|light strip|blinkin|candle", ME, "Wiring", "Lights & Indicators"),
    (r"motor (mount|plate|bracket|spacer|adapter|shaft)", SS, "Plate & Brackets", "Motor Mounts"),
    (r"\bservos?\b", ME, "Motors & Controllers", "Servos"),
    (r"\bmotors?\b|kraken|falcon 500|\bneo\b|neo 550|vortex|\bcim\b|bag motor|\b775\b|minion", ME, "Motors & Controllers", "Motors"),
    (r"pneumatic|solenoid|compressor|air (tank|storage)|push[- ]to[- ]connect|\bfittings?\b|cylinder|\bnpt\b", SS, "Pneumatics", "Pneumatics"),
    (r"bearing|bushing|plastic sleeve", HW, "Bearings & Collars", "Bearings & Bushings"),
    (r"collar", HW, "Bearings & Collars", "Shaft Collars"),
    (r"spacer|standoff|washer|shim", HW, "Spacers & Standoffs", "Spacers, Washers & Standoffs"),
    (r"\bnuts?\b|nylock|keps|t-?nut", HW, "Screws & Nuts", "Nuts"),
    (r"\brivets?\b", HW, "Screws & Nuts", "Rivets"),
    (r"screw|bolt|\bshcs\b|\bbhcs\b|\bphcs\b|socket head|button head|thread(ed)? insert|heli-?coil", HW, "Screws & Nuts", "Screws, Bolts & Ties"),
    (r"shaft|hex stock|round stock|thunderhex|\baxle", SS, "Shafts", "Shafts & Axles"),
    (r"slide|linear|elevator|lead ?screw|telescop|cascade|carriage", SS, "Linear Motion", "Slides & Elevators"),
    (r"\b(tube|tubing|extrusions?|channel|u-channel|maxtube|beam|rail)\b", SS, "Tube & Extrusion", "Tube & Extrusion"),
    (r"plate|gusset|bracket|\bangle\b|\bmounts?\b", SS, "Plate & Brackets", "Plate, Brackets & Gussets"),
    (r"polycarbonate|hdpe|delrin|acetal|sheet|bar stock|\bstock\b|aluminum (bar|rod)", SS, "Raw Material", "Sheet & Bar Stock"),
    (r"chassis|drivetrain|drive base|\bkits?\b|starter", SS, "Kits & Mechanisms", "Chassis & Robot Kits"),
    (r"intake|shooter|roller|surgical tubing|grip|flywheel|climber|winch|spool|hook|bumper|turret|ratchet & pawl|friction brake|"
     r"\bcam\b|ballast|\brope\b|\bcords?\b|brush", SS, "Kits & Mechanisms", "Mechanism Parts"),
]
EARLY = [(re.compile(p, re.I), *rest) for p, *rest in EARLY]
LATE = [(re.compile(p, re.I), *rest) for p, *rest in LATE]
PT = re.compile(r"\b(gears?|pinions?|sprockets?|pulleys?|belts?|chain|links?)\b", re.I)
NOT_PT = re.compile(r"\b(mounts?|brackets?|plates?|guards?)\b", re.I)    # a "gear motor mount" is a mount, not a gear


def classify(name: str, ptype: str, crumbs: list[str]) -> tuple[str, str, str, str, dict]:
    """(major, group, type, kind, fields) for one part."""
    f = fields(name)
    # The name alone first: a store's own category path is broad ("Bearings, Shafts, & Spacers", "Hardware & Tools") and would
    # pull a shaft into bearings or a screw into tools.  The path only decides for names no rule recognises.
    for text in (name, " | ".join([name, ptype, " > ".join(crumbs)])):
        for rx, major, group, typ in EARLY:
            if rx.search(text):
                return major, group, typ, "tool" if major == TOOLS else "part", f
        if f["part"] and PT.search(name) and not NOT_PT.search(name):   # belts, chain, gears: WCP's tree, with their fields
            g, t = place(name, f)
            return B, g, t, "part", f
        for rx, major, group, typ in LATE:
            if rx.search(text):
                return major, group, typ, "part", f
    return OTHER, "Other", "Unsorted", "part", f


def shopify_products(src: Path, file: str) -> list[dict]:
    """A store's products from fetch_shop.py's file (a list) and/or pages saved from a browser (wcp_p1.json, wcp_p2.json...: each
    {"products": [...]}), one product once.  Products tagged IGNORE ("This Page is for Reference Only" on WCP) come last, so a part
    number that also has a real product page keeps that page's name, price and address."""
    stem = Path(file).stem
    seen, out = set(), []
    for f in sorted(src.glob(f"{stem}*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for p in data.get("products", []) if isinstance(data, dict) else data:
            if p["id"] not in seen:
                seen.add(p["id"]); out.append(p)
    tags = lambda p: [t.lower() for t in (p.get("tags") if isinstance(p.get("tags"), list) else str(p.get("tags") or "").split(","))]
    return sorted(out, key=lambda p: "ignore" in [t.strip() for t in tags(p)])


def shopify(src: Path, file: str, vendor: str, base: str):
    for p in shopify_products(src, file):
        title = re.sub(r"\s*-\s*(Bore|Motor Pinion Type):.*$", "", p["title"]).strip()
        ptype = p.get("product_type") or ""
        if SKIP.search(f"{title} | {ptype}"):
            continue
        for v in p["variants"][:1] if CONFIGURATOR.search(title) else p["variants"]:
            sku = (v.get("sku") or "").strip()
            if not sku or sku.upper().endswith("AUS"):
                continue
            vals = [x.strip() for x in (v.get("title") or "").split(" / ")]
            if len(vals) != len(p["options"]):
                vals = [v.get(f"option{i + 1}") or "" for i in range(len(p["options"]))]
            opts = [o for o in (opt_text(o["name"], vals[i]) for i, o in enumerate(p["options"])) if o and o != "Default Title"]
            name = title + (f" ({', '.join(opts)})" if opts and not CONFIGURATOR.search(title) else "")
            major, group, typ, kind, f = classify(name, ptype, [])
            yield {"vendor": vendor, "sku": sku, "name": name, "price": float(v.get("price") or 0),
                   "url": f"{base}/products/{p['handle']}?variant={v['id']}", "family": title, "section": ptype,
                   "major": major, "group": group, "type": typ, "kind": kind, **f}


def pages(src: Path, file: str, vendor: str):
    for line in (src / file).read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("error") or not r.get("name"):
            continue
        crumbs = [c for c in r.get("crumbs", []) if c.strip().lower() != r["name"].strip().lower()]
        if SKIP.search(f"{r['name']} | {' > '.join(crumbs)}"):
            continue
        if r.get("options"):                # each option is a part of its own: "MAXTube - 2x1 - ... 23-Pos (47in)" REV-21-3580
            one_price = r.get("price") if r.get("price_max") in (None, r.get("price")) else 0   # an option's own price: unknown
            for o in r["options"]:
                head = r["name"].split(" - ")[0].lower().rstrip("s")            # "MAXTube", "Shaft Collar"
                name = o["name"] if head in o["name"].lower() else f"{r['name']} ({o['name']})"
                major, group, typ, kind, f = classify(name, "", crumbs)
                yield {"vendor": vendor, "sku": o["sku"], "name": name, "price": float(one_price or 0), "url": r["url"],
                       "family": r["name"], "section": " > ".join(crumbs), "major": major, "group": group, "type": typ, "kind": kind, **f}
            continue
        if not r.get("sku"):                # a product sold only by option (sizes, tooth counts): its options' own part numbers are
            slug = r["url"].rstrip("/").rsplit("/", 1)[-1].lower()  # behind remote.php, so it is one part with a page-based ID
            r["sku"] = f"{vendor.split()[0]} options: {slug}"
        major, group, typ, kind, f = classify(r["name"], "", crumbs)
        yield {"vendor": vendor, "sku": r["sku"], "name": r["name"], "price": float(r.get("price") or 0), "url": r["url"],
               "family": r["name"], "section": " > ".join(crumbs), "major": major, "group": group, "type": typ, "kind": kind, **f}


def main() -> None:
    src, out_file = Path(sys.argv[1]), Path(sys.argv[2])
    out, read = [], []
    for file, vendor, base in STORES:
        if list(src.glob(f"{Path(file).stem}*.json")):
            out += list(shopify(src, file, vendor, base)); read.append(vendor)
    for file, vendor in PAGES:
        if (src / file).exists():
            out += list(pages(src, file, vendor)); read.append(vendor)
    if not out:
        raise SystemExit(f"nothing to build: put wcp.json, am.json, ttb.json, rev.jsonl, gobilda.jsonl or vex.jsonl in {src}")
    seen, final = {}, []
    for r in out:                           # one part number once; a priced copy (its own page) beats an unpriced option of another
        key = (r["vendor"], r["sku"].lower())
        if key not in seen:
            seen[key] = len(final); final.append(r)
        elif r["price"] and not final[seen[key]]["price"]:
            final[seen[key]] = r
    out_file.write_text(json.dumps({"source": f"every product of {', '.join(read)} (built {datetime.date.today()})", "parts": final},
                                   indent=0), encoding="utf-8")
    print(len(final), "parts:", dict(collections.Counter(r["vendor"] for r in final)))
    for k, v in sorted(collections.Counter((r["major"], r["group"], r["type"]) for r in final).items()):
        print(f"  {v:5d}  {' > '.join(k)}")
    other = [r for r in final if r["major"] == OTHER]
    print(f"\n{len(other)} in Other Parts; a sample to improve the rules with:")
    for r in other[:40]:
        print(f"   {r['vendor']:12} {r['sku']:18} {r['name'][:70]}  [{r['section'][:40]}]")


if __name__ == "__main__":
    main()
