"""
All settings come from environment variables (see .env.example), so the same image runs on the team server and on a laptop.

Two shared codes instead of accounts, like Scout2429 (a shop does not want a user database), and everyone types their name once
on their phone so every stock change, wish and order says who made it:
  TEAM_CODE   needed for everything: seeing the inventory, taking parts, the wish list, checking bins, packing for an event.
              Empty = open to anyone who can reach the site (fine behind Tailscale only).
  ADMIN_CODE  the mentor who spends the money: approves and places orders, sets the budget, deletes, imports.  Required unless
              ALLOW_NO_AUTH=1 (a laptop only).
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    data_dir: Path
    team: int = 2429
    team_code: str = ""
    admin_code: str = ""
    allow_no_auth: bool = False
    # Cloudflare Access sign-in (the team portal's e-mailed code): with both set, the signed-in e-mail decides, and people need no code
    cf_team_domain: str = ""         # "<team>" of <team>.cloudflareaccess.com
    cf_aud: str = ""                 # the Access application's AUD tag
    allowed_domain: str = "lacanadaengineeringclub.org"
    extra_emails: str = ""           # comma-separated: let in without a club address (mentors, parents)
    admin_emails: str = ""           # comma-separated: admins
    skill_mentor_emails: str = ""    # comma-separated: may sign off skills in Skill2429 without being a Gear admin
    roster_key: str = ""             # shared with the portal, Scout and Scope: lets them read the team's names (GET /roster.json)
    backup_key: str = ""             # shared with the portal: its one-click backup of every site fetches this site's export with it
    public_url: str = ""             # what the QR labels point at, e.g. https://gear.yourteam.org (default: the address the page came from)
    max_upload_mb: int = 15          # an invoice PDF or a phone photo of a receipt
    seed_catalog: bool = True        # load the bundled WCP + REV belts / pulleys / sprockets / gears catalog into a new database
    read_docs: bool = True           # read the items off each uploaded invoice / receipt (PDF text, OCR for photos) in the background
    tba_auth_key: str = ""           # Pit2429's monitor: our matches, results and rank from The Blue Alliance (a read key)
    nexus_api_key: str = ""          # Pit2429's monitor: the event's live queue from frc.nexus (an API key from its settings page)
    redact_docs: bool = True         # ...and black out phone numbers and street addresses in the stored file (needs read_docs)

    @property
    def sso(self) -> bool:
        """Signing in is Cloudflare Access's e-mail code (CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD set), not the shared codes."""
        return bool(self.cf_team_domain and self.cf_aud)

    def check(self) -> None:
        if self.sso:
            if not self.admin_emails.strip():
                raise ConfigError("Set ADMIN_EMAILS (comma-separated): with Cloudflare sign-in, admins are named by e-mail.")
            return
        if not self.admin_code and not self.allow_no_auth:
            raise ConfigError("Set ADMIN_CODE (approves orders, sets the budget, deletes), or ALLOW_NO_AUTH=1 for local development only.")

    def link_secret(self) -> bytes:
        """Signs the links to stored invoices and receipts (so a phone can open a PDF in a new tab without the code header).
        Kept in the data folder, made on first use; deleting the file makes every old link stop working."""
        f = self.data_dir / ".link_secret"
        if not f.exists():
            self.data_dir.mkdir(parents=True, exist_ok=True)
            f.write_text(secrets.token_hex(32))
        return f.read_text().strip().encode()

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(_env("DATA_DIR", "./data")),
            team=int(_env("TEAM_NUMBER", "2429")),
            team_code=_env("TEAM_CODE"),
            admin_code=_env("ADMIN_CODE"),
            allow_no_auth=_env("ALLOW_NO_AUTH") == "1",
            cf_team_domain=_env("CF_ACCESS_TEAM_DOMAIN"),
            cf_aud=_env("CF_ACCESS_AUD"),
            allowed_domain=_env("ALLOWED_DOMAIN", "lacanadaengineeringclub.org"),
            extra_emails=_env("EXTRA_EMAILS"),
            admin_emails=_env("ADMIN_EMAILS"),
            skill_mentor_emails=_env("SKILL_MENTOR_EMAILS"),
            roster_key=_env("ROSTER_KEY"),
            backup_key=_env("BACKUP_KEY"),
            public_url=_env("PUBLIC_URL").rstrip("/"),
            max_upload_mb=int(_env("MAX_UPLOAD_MB", "15")),
            seed_catalog=_env("SEED_CATALOG", "1") != "0",
            read_docs=_env("READ_DOCS", "1") != "0",
            redact_docs=_env("REDACT_DOCS", "1") != "0",
            tba_auth_key=_env("TBA_AUTH_KEY"),
            nexus_api_key=_env("NEXUS_API_KEY"),
        )
