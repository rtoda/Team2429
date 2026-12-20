"""The team's names by sign-in e-mail, read from Gear2429 (Skill2429's people list is the team's one list of names).

Every team site shows the same name for the same e-mail: the one on that list.  The list is fetched over the shop network
(ROSTER_URL, e.g. http://<server-lan-ip>:8020, which skips Cloudflare) with the shared ROSTER_KEY, and kept for a minute.  When it
cannot be read (no key set, Gear restarting), a name falls back to stand_in(): a first name and last initial made from the
e-mail, never the address itself, and nothing breaks.

The same file is copied into portal_web/, scout_web/ and scope_web/ (each app is its own Docker build); keep the copies the same.
Gear's gear_web/skills.py has its own stand_in(), which must give the same names.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request


def stand_in(email: str) -> str:
    """A name for an e-mail nobody has named yet: "ana.rodriguez@..." -> "Ana R"; "arodriguez27@..." -> "Arodriguez".
    Pages show names, never other people's e-mail addresses."""
    parts = [p for p in re.split(r"[._+-]+", re.sub(r"\d+", "", (email or "").split("@")[0])) if p]
    if not parts:
        return "Someone"
    first = parts[0][:1].upper() + parts[0][1:].lower()
    return f"{first} {parts[-1][:1].upper()}" if len(parts) > 1 else first


class Roster:
    def __init__(self, url: str = "", key: str = "", ttl: float = 60.0, fetch=None) -> None:
        self.url, self.key, self.ttl = (url or "").rstrip("/"), key or "", ttl
        self._fetch = fetch or self._http
        self._names: dict[str, str] = {}
        self._at = 0.0
        self._lock = threading.Lock()

    def _http(self) -> dict[str, str]:
        req = urllib.request.Request(self.url + "/roster.json", headers={"X-Roster-Key": self.key, "User-Agent": "team2429-roster"})
        with urllib.request.urlopen(req, timeout=2) as r:
            return json.loads(r.read().decode("utf-8"))["names"]

    def names(self) -> dict[str, str]:
        if not (self.url and self.key):
            return {}
        with self._lock:
            if time.time() - self._at > self.ttl:
                self._at = time.time()                  # a failed read is not retried for a minute either: no slow pages
                try:
                    self._names = {k.lower(): v for k, v in self._fetch().items()}
                except Exception:  # noqa - Gear down or the key wrong: keep the last list, or none
                    pass
            return self._names

    # ---- the team roster (the portal's Roster page): asked on behalf of a signed-in member, whom Gear checks
    def call(self, method: str, path: str, as_email: str, body: dict | None = None) -> tuple[int, dict]:
        """(status, answer) from Gear.  Gear decides what this member may see and change; an error comes back as Gear worded it."""
        if not (self.url and self.key):
            return 503, {"detail": "the roster is not connected (ROSTER_URL and ROSTER_KEY in .env)"}
        req = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Roster-Key": self.key, "X-Roster-As": as_email, "Content-Type": "application/json",
                                              "User-Agent": "team2429-roster"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                out = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8"))
            except ValueError:
                return e.code, {"detail": f"Gear answered {e.code}"}
        except Exception:  # noqa - Gear restarting, or the network
            return 503, {"detail": "Gear2429 cannot be reached just now: try again in a minute"}
        if method != "GET":
            self._at = 0.0                              # a name may have changed: read the list again next time
        return 200, out

    def name(self, email: str) -> str:
        email = (email or "").strip().lower()
        return self.names().get(email) or stand_in(email)
