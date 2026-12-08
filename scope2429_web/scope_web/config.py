"""
All the server's settings come from environment variables (see .env.example), so the same image runs on the team server and on a laptop.

The site is open to anyone with the address, but the server still refuses to start unless it knows how an admin signs in: a site on which
nobody could ever change the important data would be a mistake, and one that quietly makes everybody an admin is worse.  Set
ALLOW_NO_AUTH=1 for local development only.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# Settings that are secrets.  Once they have been read they are taken out of the process's environment, so the programs the site
# starts on uploaded files (owlet, ffmpeg, yt-dlp's JavaScript runtime) are not handed them.  TUNNEL_TOKEN belongs to the
# Cloudflare Tunnel container and is never read here: docker-compose.yml also blanks it for this one.
SECRET_ENV = ("TUNNEL_TOKEN", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "SESSION_SECRET", "ADMIN_PASSWORD", "TEAM_PASSWORD",
              "TBA_AUTH_KEY", "MATCH13_API_KEY", "ROSTER_KEY", "BACKUP_KEY")
_from_env = None


def settings_from_env() -> "Settings":
    """The settings, read from the environment once; the secrets are then removed from it (see SECRET_ENV).  Asking again gives
    the same settings, so creating the app twice in one process still works."""
    global _from_env
    if _from_env is None:
        _from_env = Settings.from_env()
        for name in SECRET_ENV:
            os.environ.pop(name, None)
    return _from_env


@dataclass
class Settings:
    data_dir: Path
    max_upload_mb: int = 250
    frame_ancestors: str = "'self'"          # who may embed the pages in an <iframe> (space-separated origins)
    cf_team_domain: str = ""                 # Cloudflare Access: "<team>" of <team>.cloudflareaccess.com
    cf_aud: str = ""                         # Cloudflare Access: the application's AUD tag
    team_password: str = ""                  # older name of ADMIN_PASSWORD: used as the admin password when that is not set
    session_secret: str = ""                 # signs the admin's session cookie; empty = a random key kept in the data folder
    upload_limit_per_hour: int = 20          # uploads one visitor (not an admin) may make per hour; 0 = no limit
    attach_limit_per_hour: int = 60          # .hoot / console files one visitor may add to matches per hour; 0 = no limit
    console_max_mb: int = 20                 # largest console log taken (it is text; a robot log may be max_upload_mb)
    min_free_gb: float = 2.0                 # uploads and video downloads are refused when the data disk has less free; 0 = never
    hoot_timeout_s: int = 600                # owlet (CTRE's hoot converter) is stopped after this long on one file
    allow_no_auth: bool = False
    render_height: int = 540                 # MP4 size: 360 / 540 / 720 (the dashboard canvas is 2x that tall)
    tba_auth_key: str = ""                   # The Blue Alliance read key (optional: finds the match video); never sent to the browser
    match13_api_key: str = ""                # match13.com read key (optional: alliances, win odds, predicted score); never sent to the browser
    admin_emails: str = ""                   # Cloudflare Access: comma-separated emails that are admins (change important data)
    roster_url: str = ""                     # Gear2429 on the shop network: the team's names by e-mail (scope_web/roster.py)
    roster_key: str = ""
    backup_key: str = ""             # the portal's one-click backup of every site (BACKUP_KEY, same in the portal's .env)
    admin_password: str = ""                 # password mode: this password signs in as an admin
    auto_sync: bool = True                   # line a log up with its TBA video as soon as the link is found (the desktop app does this on loading a video)
    auto_render: bool = False                # render a dashboard-only MP4 as soon as a log is uploaded (off: the match video is added first, then Render MP4)
    require_login: bool = False              # nothing is shown before sign-in (the site turns this on: REQUIRE_LOGIN)
    require_all_files: bool = False          # a match is processed only when its .wpilog, .hoot and console .log are all here (the site turns this on: REQUIRE_ALL_FILES)
    field_config: str = ""                   # a field config.json; empty = the one bundled with Scope2429

    @property
    def auth_mode(self) -> str:
        if self.cf_team_domain and self.cf_aud:
            return "cloudflare"
        if self.admin_secret:
            return "password"
        if self.allow_no_auth:
            return "none"
        raise ConfigError(
            "No admin sign-in configured.  Set CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD (the team's Cloudflare Access application, recommended) or "
            "ADMIN_PASSWORD, or ALLOW_NO_AUTH=1 for local development only.")

    @property
    def admin_secret(self) -> str:
        """The admin password in password mode."""
        return self.admin_password or self.team_password

    @property
    def admins(self) -> set:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @staticmethod
    def frame_ancestors_from(origins: str) -> str:
        """FRAME_ANCESTORS is a plain list of sites ("https://www.team.org https://sites.google.com"); 'self' is always added.
        Anything that could end the header value or add a second directive is refused."""
        if not re.fullmatch(r"[A-Za-z0-9.:/*_ -]*", origins):
            raise ConfigError("FRAME_ANCESTORS may only list sites separated by spaces, e.g. https://www.team.org https://sites.google.com")
        return "'self'" + (" " + " ".join(origins.split()) if origins.split() else "")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(_env("DATA_DIR", "./data")),
            max_upload_mb=int(_env("MAX_UPLOAD_MB", "250")),
            frame_ancestors=cls.frame_ancestors_from(_env("FRAME_ANCESTORS")),
            cf_team_domain=_env("CF_ACCESS_TEAM_DOMAIN"),
            cf_aud=_env("CF_ACCESS_AUD"),
            team_password=_env("TEAM_PASSWORD"),
            session_secret=_env("SESSION_SECRET"),
            upload_limit_per_hour=int(_env("UPLOAD_LIMIT_PER_HOUR", "20")),
            attach_limit_per_hour=int(_env("ATTACH_LIMIT_PER_HOUR", "60")),
            console_max_mb=int(_env("CONSOLE_MAX_MB", "20")),
            min_free_gb=float(_env("MIN_FREE_GB", "2")),
            hoot_timeout_s=int(_env("HOOT_TIMEOUT_S", "600")),
            allow_no_auth=_env("ALLOW_NO_AUTH") == "1",
            render_height=int(_env("RENDER_HEIGHT", "540")),
            tba_auth_key=_env("TBA_AUTH_KEY"),
            match13_api_key=_env("MATCH13_API_KEY"),
            admin_emails=_env("ADMIN_EMAILS"),
            roster_url=_env("ROSTER_URL"),
            roster_key=_env("ROSTER_KEY"),
            backup_key=_env("BACKUP_KEY"),
            admin_password=_env("ADMIN_PASSWORD"),
            auto_sync=_env("AUTO_SYNC", "1") != "0",
            auto_render=_env("AUTO_RENDER", "0") == "1",
            require_login=_env("REQUIRE_LOGIN", "1") != "0",
            require_all_files=_env("REQUIRE_ALL_FILES", "1") != "0",
            field_config=_env("FIELD_CONFIG"),
        )
