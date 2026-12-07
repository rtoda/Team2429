"""
All settings come from environment variables (see .env.example), so the same image runs on the team server and on a laptop.

Two shared codes instead of accounts (a small team does not want a user database at a venue):
  SCOUT_CODE  typed once on each team member's phone; needed to see anything about an event and to submit forms.  Empty = the site is
              open to anyone who can reach it (fine behind Tailscale, not on a public tunnel: the pick list holds do-not-pick flags).
  ADMIN_CODE  changes the pick list, deletes and imports entries, and lets the video-analysis worker write.  Required unless ALLOW_NO_AUTH=1.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    pass


EVENT_RE = re.compile(r"^\d{4}[a-z0-9]{2,20}$")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    data_dir: Path
    team: int = 2429
    event: str = ""                  # default event key, e.g. 2026cagle; the page can switch to any other
    tba_auth_key: str = ""           # The Blue Alliance read key (optional: adds OPR / DPR); never sent to the browser
    match13_api_key: str = ""        # match13.com read key (optional: per-match odds and expected points); never sent to the browser
    scout_code: str = ""
    admin_code: str = ""
    allow_no_auth: bool = False
    # Cloudflare Access sign-in (the team portal's e-mailed code): with both set, the signed-in e-mail decides, and people need no code
    cf_team_domain: str = ""         # "<team>" of <team>.cloudflareaccess.com
    cf_aud: str = ""                 # the Access application's AUD tag
    allowed_domain: str = "lacanadaengineeringclub.org"
    extra_emails: str = ""           # comma-separated: let in without a club address (mentors, parents)
    admin_emails: str = ""           # comma-separated: admins
    roster_url: str = ""             # Gear2429 on the shop network: the team's names by e-mail (scout_web/roster.py)
    roster_key: str = ""
    backup_key: str = ""             # the portal's one-click backup of every site (BACKUP_KEY, same in the portal's .env)
    statbotics_url: str = "https://api.statbotics.io/v3"

    @property
    def sso(self) -> bool:
        """Signing in is Cloudflare Access's e-mail code (CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD set), not the shared codes."""
        return bool(self.cf_team_domain and self.cf_aud)

    def check(self) -> None:
        if self.sso and not self.admin_emails.strip():
            raise ConfigError("Set ADMIN_EMAILS (comma-separated): with Cloudflare sign-in, admins are named by e-mail.")
        if not self.sso and not self.admin_code and not self.allow_no_auth:
            raise ConfigError("Set ADMIN_CODE (changes the pick list, deletes entries), or ALLOW_NO_AUTH=1 for local development only.")
        if self.event and not EVENT_RE.match(self.event):
            raise ConfigError(f"EVENT_KEY {self.event!r} does not look like an event key such as 2026cagle")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(_env("DATA_DIR", "./data")),
            team=int(_env("TEAM_NUMBER", "2429")),
            event=_env("EVENT_KEY").lower(),
            tba_auth_key=_env("TBA_AUTH_KEY"),
            match13_api_key=_env("MATCH13_API_KEY"),
            scout_code=_env("SCOUT_CODE"),
            admin_code=_env("ADMIN_CODE"),
            allow_no_auth=_env("ALLOW_NO_AUTH") == "1",
            cf_team_domain=_env("CF_ACCESS_TEAM_DOMAIN"),
            cf_aud=_env("CF_ACCESS_AUD"),
            allowed_domain=_env("ALLOWED_DOMAIN", "lacanadaengineeringclub.org"),
            extra_emails=_env("EXTRA_EMAILS"),
            admin_emails=_env("ADMIN_EMAILS"),
            roster_url=_env("ROSTER_URL"),
            roster_key=_env("ROSTER_KEY"),
            backup_key=_env("BACKUP_KEY"),
        )
