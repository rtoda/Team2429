# Gear2429

The team's app for parts and tools, in the shop and the pit. It covers:

- what is in each bin, and how many are left
- a wish list of what we need, which becomes orders
- past orders, with their invoices and receipts
- periodic inventory checks

It is built to stop duplicate orders on a tight budget. Whenever someone types a wish or a new part, the page shows what is already
in stock, on order or wished for.

It runs like Scout2429: one FastAPI app, one SQLite file plus a folder of stored invoices, and one page designed for iPhones, in
Docker on the team server. It is live at https://gear.frc2429.org. One-page guides for students and mentors, the tutorial videos
and the shop rules are in `docs/`.

The same app also serves two more sites, each with its own database so a problem there cannot touch the inventory:

- **Skill2429** at `/skills` (`skills.db`): see [Skill2429](#skill2429).
- **Pit2429** at `/pit` (`pit.db`): see [Pit2429](#pit2429).
- **Make2429** at `/make` (`make.db`): see [Make2429](#make2429).

Each site's top row lists only its own pages; **← Team2429** goes back to the portal, where every site has a tile.

## Who sees what

People sign in with their club e-mail through Cloudflare Access (the same sign-in as the portal); admins are listed in
`ADMIN_EMAILS`. Without Cloudflare (a laptop, or Tailscale only) the shared `TEAM_CODE` / `ADMIN_CODE` are used instead.

| | Students | Mentor (admin) |
|---|---|---|
| Tabs | Home, Find, Bins, Wish list, Check, Labels, Help, Settings | Also Pit (trips) |
| Wish list | Add wishes; see what is on order and past orders with their invoices | Turn wishes into orders, approve, mark ordered, attach invoices, add receipts |
| Bins | Add bins, fill them from the catalog, print their labels, take and return parts, check them | Also merge or delete bins, travel crates |
| Parts | Add parts, edit them | Also archive or **delete** a part (a part's page → Edit). Delete is for a wrong entry: its bin counts and history go too; a part on an order or a receipt can only be archived, and a built-in catalog part comes back with the next catalog update |
| Settings | Name, theme | Also categories, budget, the catalog, robot parts lists, **Export everything**, spreadsheet import |

**Robot parts lists** (optional, for build season) are not in the menu: Settings → Robot parts lists. Each robot lists the parts it
carries, so a part's page shows what is on a robot and not spare.

## Categories and the catalog

- **WCP's category tree.** The categories follow WCP's store: major category › group › type. For example, *Belts, Chain & Gears ›
  Belts & Pulleys › HTD Pulleys*. The major categories are:
  - Belts, Chain & Gears
  - Gearboxes
  - Hardware & Fasteners
  - Machines & Tools
  - Motors & Electronics
  - Systems & Structure
  - Wheels & Hubs

  Belts, Chain & Gears comes with WCP's groups and types; the vendor catalog adds groups and types under the other majors (and
  *Other Parts* for what no rule places). The mentor can add more in Settings.
- **What gets filed where.** Bins and parts are filed under a type. Each type's colour is the colour of the bin lid and the label
  band.
- **The built-in catalog.** About **7,900 parts from WCP, REV, AndyMark and ThriftyBot**, in three files under `gear_web/seed/`.
  How they are built and refreshed is in [`docs/catalog_src/README.md`](docs/catalog_src/README.md).
  - `gear_web/seed/catalog_vendors.json`: **every product** of the four vendors (rebuilt 2026-11-21: WCP 2,037, REV 947,
    AndyMark 4,402, ThriftyBot 477). REV products sold by option are one part per option, with REV's own part number:
    each MAXTube length (REV-21-3580...), each MAX Pattern Plate size. An option's price is not on REV's page, so those come in at
    $0 when the options cost different amounts.
  - `gear_web/seed/catalog_bcg.json`: **741 WCP and REV** parts, read from wcproducts.com and revrobotics.com on 2026-11-03.
  - `gear_web/seed/catalog_ttb_am.json`: **487 AndyMark and ThriftyBot** parts (321 + 166), read from each store's public product
    feed (`/products.json`) on 2026-11-05. Every option of a product is its own part: AndyMark's "Standard 20 DP Gears" alone is 68
    parts (bore × teeth × material), each with its own am- number and price. Their round-bore and bolt-circle gears got a new type,
    **Round Bore Gears**.
  - **First load:** each catalog loads once, when a database is first created or when an update brings a new one, with nothing in
    stock.
  - **Loading again** (Settings → Catalog) only adds parts that are missing.
  - **REV-only types:** REV families that WCP does not sell have their own types: MAXSpline Gears, RT25 Pulleys & Belts, and Round
    Belts & Cord.
  - **HXL (WCP, 2026):** a part whose name gives an HXL bore or ID has bore **HXL**, and HXL-bore gears have their own type,
    **HXL Bore Gears**. A database that had them under Round Bore Gears moves them there on its next start (a gear the team
    filed somewhere else stays put).
- **Find.** Tap down the tree and filter by pitch, bore, vendor and teeth, or type a search. **Only what we have** is on by default;
  untick it to search the whole catalog.
- **Filling a bin.** Make one bin per type, for example *HTD Pulleys*. A student scans it and, in **Add parts to this bin**, types a
  part number and a quantity, then the next. `WCP-1754`, `wcp1754` and `1754` all mean WCP-1754, and `21-3024` means REV-21-3024. Only
  an exact part number is added; a partial one offers the matching numbers to pick from, so a typo never stocks the wrong part. Each
  add has an **undo**. Filling an empty bin from a list of every catalog part of its type still works (link under the box).
- **The complete inventory.** **Bins → Full inventory list**: every bin with what it holds, a search box, **Print**, and
  **Spreadsheet** (CSV: bin, part number, vendor, name, quantity, catalog price and value).
- **Labels for the Brother PT-D600.** **Labels → Label maker pictures** draws the chosen labels for 24 mm tape (QR, logo, Gear2429,
  bin code, name, gear.frc2429.org), black and white at 360 dpi, up to 8 in one picture with cut marks. Open the picture in
  P-touch Editor and print.
- **Counted or level only.** Counted items get − / + and a remaining count. Hardware & Fasteners is tracked only as plenty / low /
  out.

## Wish list, orders, invoices

The **Wish list** tab has three views:

- **Wishes.** Students add what they need: description, what it is for, quantity, part number, price each, lead time, who needs it
  and when.
  - From the need-by date and the lead time it works out an **order by** date. Anything past that date shows as **order now** on the
    home page.
  - The yellow box that appears while typing shows anything similar that is already in stock, on order or wished for.
  - **Show: open / on an order / all.** Open wishes are the ones no order has taken yet.
  - **Sort: date needed / who asked / vendor.** Who asked and vendor group the wishes (A to Z, case ignored, blank last) with a
    count and total. By vendor, the mentor's **Pick all** ticks every open wish of that vendor, ready for **Make these one order**.
    The page remembers the choice on that device.
  - Mentors see the steps from wish to order in a yellow box above the list (fold it away once read), and the **Make these one
    order** bar stays at the bottom of the screen while there are open wishes.
- **On order.** The mentor ticks wishes from one vendor and makes them one order: requested → approved → ordered → shipped. When it
  arrives, **It arrived…** puts each line into a bin and the stock goes up.
- **Past orders & invoices.** Received and cancelled orders, each with its invoices. Receipts that do not belong to an order are
  listed here too (the mentor adds them). Everything here is searchable, and receipts count toward the budget.

## Purchased items: read off the invoices and receipts

**Wish list → Past orders & invoices → Add receipts or invoices** (at the top; mentor only) takes several PDFs or photos at once.
Each one is read in the background:

- **Reading the text:** text PDFs are read directly. Photos, and scans with no text in them, go through OCR (RapidOCR: on the NAS's
  CPU, nothing is sent anywhere). A photo takes about 5 seconds.
- **Finding the items:** readers for WCP, REV, AndyMark, McMaster-Carr, DigiKey, Amazon order pages, Ace Hardware till receipts
  and Shopify order e-mails (Carbide 3D), plus a general reader that keeps a line only when its quantity × price matches its
  total.
- **Filling in the document:** the vendor, date, order number and total are filled in where they were left blank; anything typed in
  is kept.
- **Checking:** the items are checked against the document's subtotal. A document that does not add up is marked *check the items*.

**Wish list → Purchased items** lists every line read: date, vendor, part number, what, quantity, price each, total and who bought
it. It is searchable and downloads as a spreadsheet. A line whose part number is in the catalog links to that part.

Click a document to see its items. The mentor can correct them, add or remove lines, and change who bought it. A corrected document
is never overwritten by a later reading unless the mentor presses **Read it again**. **Read all documents** reads the documents
uploaded before this feature existed. `READ_DOCS=0` in `.env` turns the reading off.

**Privacy: phone numbers and street addresses are blacked out.** While a document is read, every phone number and every street
address (with its city, state and ZIP line) is covered with a solid black box in the stored file. Names are kept. That includes
the vendor's own address and phone, and a store rewards number (it is a phone number).

- **Photos** are saved again with the boxes, which also drops their EXIF data (GPS location).
- **PDFs** are rebuilt from images of their pages with the boxes burned in, because a box drawn over PDF text leaves the text
  underneath. They are a little bigger and their text can no longer be selected.
- **The original is not kept.** The text as read, with those parts removed, is kept so that **Read it again** still works.
- **On start,** the app does this to every stored document that has not been done yet (documents uploaded before this version
  included).
- `REDACT_DOCS=0` in `.env` turns it off.

Tested on 19 real invoices and receipts (WCP, McMaster, DigiKey, AndyMark, Amazon PDFs and a phone screenshot, Ace Hardware photos,
Carbide 3D): every one read, and every one added up to its subtotal.

## Inventory check

The **Check** page lists the bins that are due: not checked within the set interval (60 days by default).

1. Open a bin and press **Check this bin**. It shows what the records say is in the bin.
2. Tap ✓ for each row that is right, fix any count that is wrong, and add anything found that is not listed.
3. Save. The differences become logged corrections.

## Skill2429

`gear.frc2429.org/skills`: each student's skills as trees (tree → category → skill), signed off by mentors. Pages: Overview, Trees,
Sign off, Edit trees (mentors), Help.

- **Who signs off:** Gear's admins and `SKILL_MENTOR_EMAILS`. A student leader can be allowed to sign off chosen trees.
- **Requests:** a student asks for a sign-off on a skill; the request waits on the mentor's Sign off page.
- **The team's names:** Skill2429's people are the team's one list of names (and the roster: Slack display name, interest...),
  which the portal, Scout and Scope read with `ROSTER_KEY`. `tools/import_roster.py` imports a spreadsheet.
- **Privacy:** pages show people by name (first name and last initial), never by e-mail. Someone who has not set a name yet
  shows as a stand-in made from the address (`maria.lopez@...` is "Maria L"; `stand_in()` in `skills.py` and in the other sites'
  `roster.py`). A mentor's page names people by e-mail; everyone else's page gets an alias for each person instead (`alias()`,
  a keyed hash whose key is kept in `skills.db`), and the roster gives e-mails only to mentors and to the person themselves.
  The roster keeps no phone numbers: any old ones are wiped when Gear starts.
- **Tree files** use Gearbox's Skill Tree layout (FRC 1648), so teams can trade them; the code is our own.

## Pit2429

`gear.frc2429.org/pit`: the pit crew's page at events. Our own code (the idea follows Gearbox's pit app). Pages: Overview,
Batteries, Checklists, Archives, Monitor, Settings.

- **Batteries:** each battery is charging, charged, next, in the robot or used, with timers and notes. Putting one in the robot
  moves the old one to used; marking one next moves the old next back to charged. Admins add and remove batteries; each has a
  label with a QR code (`/bat/<id>`).
- **Checklists:** "Before queuing" and "After the match" to start with; tick items, report issues, archive a run (unticks
  everything and clears resolved issues).
- **Monitor:** our next match, a countdown to queuing, how many matches away, results and rank. Needs `TBA_AUTH_KEY` (The Blue
  Alliance) and, for the live queue, `NEXUS_API_KEY` (frc.nexus); both optional, and both stay on the server.

## Make2429

`gear.frc2429.org/make`: the parts we make ourselves, and the requests to the shop to make them. Our own code (ideas from Chief
Delphi threads on part numbering and shop tracking). Pages: Shop, Parts, a part, a request, Naming (the rules), **▶ Video** (a
2-minute tutorial with captions, `docs/Make2429_Tutorial.mp4`, made by `docs/video_src/make_make_video.py`), Settings (admins).

- **Part numbers:** `27-INT-014B Intake side plate [AL250]` = season 27, subsystem INT, number 014, revision B, material AL250.
  **Parts → New part** hands out the next free number in that subsystem, so two people never take the same one; a number is never
  reused, even after a delete. The page shows the name to give the part in Onshape (with a Copy button); paste the Onshape link
  back into the part. A part still being designed is named `WIP ...` in Onshape and gets no number yet.
- **Revisions:** **New revision** on a part moves it to the next letter (A, B ... Z, AA). Requests still open at the old letter get
  a note and a "CAD is now rev B" flag, and **Make rev B instead** moves a request to the new letter.
- **Files:** each part holds several files under **Files**: DXF (CNC router), DWG, SVG, a PDF drawing, STEP, STL, 3MF, OBJ,
  CAM output (NC, G-code, TAP) or a photo, up to `MAX_UPLOAD_MB` each. Each file is marked with the part's revision when it came,
  and an older letter shows **old rev**. The request page shows the part's files too, so the machinist finds the DXF there. Files
  are always sent as downloads; the person who added one, or an admin, can remove it. They live in `make_files/` next to `make.db`.
- **The shop:** **Ask the shop** on a part (how many, needed by, priority, a note) puts a card on the **Shop** board: Requested →
  Making → Finishing → Done (or On hold, Cancelled). **I'll make it** puts your name on it. Filter by process or "Mine". Every
  status change and comment is kept on the request with who and when. The board refreshes itself every 20 seconds.
- **Who:** anyone signed in adds parts, asks for them and moves requests. Admins delete parts, set a revision letter by hand, and
  change the settings: the season (two digits; from August the next year's is the default), the processes (CNC router, Mill,
  Lathe, 3D print, Hand tools to start with; there is no laser cutter, and a mentor adds one here if that changes) and the subsystem codes (DRV, INT, SHO, ELV, CLM, FRM, ELE, MSC to start with;
  a code with parts under it stays).
- **Not yet:** reading parts from Onshape (its API allows about 2,500 calls a year on the education plan), links to Gear's wish
  list for stock. Add them when the team needs them.

## Mentor: export everything

**Settings → Export everything** downloads one zip containing:

- `gear2429.json`: every table of the database
- `items.csv`, `orders.csv`, `wishlist.csv`
- `docs/`: every stored invoice and receipt file
- `skills.db`, `pit.db` and `make.db`: Skill2429's, Pit2429's and Make2429's databases
- `make_files/<part number>/`: every part's files (DXF, drawings...)
- `source/`: the app's code (never `.env`), and `README.md` / `CLAUDE.md` describing every table

The portal's **Download everything** includes this zip (it fetches it with `BACKUP_KEY`, only over the server's private network).

## Setup and updates on the team server

The app lives in `/path/to/scope/code/gear2429_web`, and its data in `/path/to/scope/gear` (the real server address and paths are
kept off git, in the admin's `NAS_NOTES.local.md`). The settings are in `.env` (copy `.env.example`; its comments explain each
one): Cloudflare sign-in (`CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, `ADMIN_EMAILS`),
`SKILL_MENTOR_EMAILS`, `ROSTER_KEY`, `BACKUP_KEY`, `PUBLIC_URL`, `DATA_PATH`, and Pit2429's `TBA_AUTH_KEY` and `NEXUS_API_KEY`.

To update, run this on the laptop, in the `Team2429/` folder:

```
tools/pack.sh gear2429_web
scp /tmp/team2429.tgz <user>@<server>:/tmp/
```

Then on the NAS:

```
cd /path/to/scope/code && sudo tar -xzf /tmp/team2429.tgz && cd gear2429_web && sudo docker compose up -d --build
```

The team's Cloudflare Tunnel ([`tunnel2429/`](../tunnel2429)) reaches Gear as `http://gear:8020` on the `team2429` Docker network
(made once per server: `sudo docker network create team2429`), and so do the portal, Scout and Scope for the team's names
(`ROSTER_URL=http://gear:8020`). Port 8020 is open to the server itself only; `GEAR_BIND=0.0.0.0` in `.env` opens it to the network.

The database upgrades itself on start. A database from an earlier version gets the WCP tree and the catalog; anything already entered
is kept. A rebuilt catalog file loads by itself on the restart.

**Backup:** snapshot the `/path/to/scope/gear` dataset, and keep an **Export everything** zip.

## Development

```
pip install -r requirements.txt pytest httpx      # or the root requirements.txt, which has them
ALLOW_NO_AUTH=1 uvicorn gear_web.app:create_app --factory --reload --port 8020
python -m pytest tests -q          # SEED_CATALOG=0 in a .env skips loading the catalog
```

## Status and limits

- **Tested:**
  - 89 automated tests (2 more skip without a sample file), including the catalogs (REV options becoming parts), adding to a bin
    by part number, the inventory list, the WCP tree, filtering, filling a bin, sub-categories, reading invoices and blacking out
    phone numbers and addresses, Cloudflare sign-in, the roster, Skill2429, Pit2429, the export zip, and upgrading a database from
    the first version.
  - Every page opened in Chrome as a student and as the mentor, at laptop size and as an emulated iPhone 13, with no script errors and
    no page scrolling sideways.
  - Students see none of the mentor's parts of the page.
- **Not tested:** a real iPhone camera scanning a printed label.
- **The catalog is a snapshot** (vendor catalog 2026-11-21, belts and gears 2026-11-03 / 11-05). Vendor prices and parts change.
  Loading the catalog again only adds parts that are missing and fills empty fields; it does not update prices.
- **Changes need a connection.** A phone with no signal can still read the last pages it loaded, but changes are refused rather than
  queued.
- **Not in the catalog:** goBILDA and VEX (FTC / VEX vendors; the scripts can add them).
