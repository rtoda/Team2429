"""Fills the team roster from a members list, keeping only each person's first name, last initial and club e-mail.

Two steps, so the members file (birth dates, addresses, phones...) never leaves your laptop:

  1. on the laptop:   python tools/import_roster.py strip "Members.csv" roster_min.csv
        reads ONLY the columns "First name", "Last name" and "Lcec email"; writes first, last initial and e-mail.  Nothing else is read.
  2. on the server:   (copy roster_min.csv up)   docker compose exec gear python tools/import_roster.py load /tmp/roster_min.csv
        adds each person to the roster.  Someone already on the roster is left exactly as they are.   --dry-run  shows what would happen.

Nobody is made a mentor or a leader: they are students until a mentor changes that on the roster page.
"""
import csv
import re
import sys
from pathlib import Path

CLUB = "lacanadaengineeringclub.org"
TYPOS = {"lcanadaengineeringclub.org": CLUB}                       # a mistyped club domain in the list: fixed, and reported
USED = ("First name", "Last name", "Lcec email")                    # the only columns ever read


def strip(src: Path, dst: Path) -> None:
    people, seen, notes = [], set(), []
    with open(src, newline="", encoding="utf-8-sig") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            first, last, mail = (" ".join((row.get(k) or "").split()) for k in USED)
            mail = mail.lower().replace(" ", "")
            user, _, dom = mail.partition("@")
            if dom in TYPOS:
                notes.append(f"line {n}: {mail} -> {user}@{TYPOS[dom]} (the domain was mistyped)")
                dom = TYPOS[dom]
            if not first or not user or dom != CLUB:
                notes.append(f"line {n}: skipped ({first or '?'}: no club e-mail)")
                continue
            mail = f"{user}@{dom}"
            if mail in seen:
                notes.append(f"line {n}: skipped, {mail} is listed twice")
                continue
            seen.add(mail)
            people.append((first, last[:1].upper(), mail))
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["first", "last_initial", "email"])
        w.writerows(people)
    print(f"{len(people)} people written to {dst} (first name, last initial, e-mail)")
    for line in notes:
        print("  note:", line)


def load(src: Path, dry: bool) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fastapi import HTTPException
    from gear_web.config import Settings
    from gear_web.skills import SkillStore, short_name

    store = SkillStore(Settings.from_env().data_dir)
    have = {p["id"] for p in store.people()}
    added = left = 0
    with open(src, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            pid, first, last = r["email"].strip().lower(), r["first"].strip(), r["last_initial"].strip()[:1].upper()
            if not re.match(r"^[^@\s]+@" + re.escape(CLUB) + "$", pid):
                print("  skipped (not a club e-mail):", pid)
                continue
            if pid in have:
                left += 1
                print("  already on the roster, left alone:", pid)
                continue
            name = short_name(first, last)
            if dry:
                print("  would add:", name, pid)
                added += 1
                continue
            try:
                store.add_person(pid, name)
                store.set_details(pid, first=first, last=last)
                added += 1
            except HTTPException as e:
                print(f"  NOT added {pid}: {e.detail}")
    print(f"{'would add' if dry else 'added'} {added}, left alone {left}")


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(a) == 3 and a[0] == "strip":
        strip(Path(a[1]), Path(a[2]))
    elif len(a) == 2 and a[0] == "load":
        load(Path(a[1]), "--dry-run" in sys.argv)
    else:
        sys.exit(__doc__)
