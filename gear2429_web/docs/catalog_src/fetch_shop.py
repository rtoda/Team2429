"""Download a Shopify store's whole public product feed (products.json, 250 per page), politely: one page every few seconds."""
import json, sys, time, urllib.error, urllib.request
from pathlib import Path
base, out = sys.argv[1], Path(sys.argv[2])
allp, page = [], 1
while True:
    for tries in range(6):
        req = urllib.request.Request(f"{base}/products.json?limit=250&page={page}", headers={"User-Agent": "Mozilla/5.0 (Gear2429 catalog builder)"})
        try:
            data = json.loads(urllib.request.urlopen(req, timeout=60).read())["products"]
            break
        except urllib.error.HTTPError as e:              # 429: wait as long as the store asks (Retry-After), else back off
            if e.code in (401, 403, 404):                # refused or gone: stop, never keep knocking
                raise SystemExit(f"{e.code} from {base}: the store is refusing these requests. Try another day or another network.")
            wait = int(e.headers.get("Retry-After") or 0) or 15 * (tries + 1)
            print("page", page, e.code, "waiting", wait + 5, "s"); time.sleep(wait + 5)
        except Exception as e:
            print("page", page, "retry after", e); time.sleep(15 * (tries + 1))
    else:
        raise SystemExit("gave up")
    print("page", page, len(data)); allp += data
    if len(data) < 250:
        break
    page += 1; time.sleep(4)
for p in allp:
    p.pop("body_html", None); p.pop("images", None); p.pop("image", None)
out.write_text(json.dumps(allp), encoding="utf-8")
print(len(allp), "products")
