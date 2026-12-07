"""
Who is who on the site.

Anyone with the address may look at everything and work on *practice* logs.  Only an admin may change important data, so the one thing a
visitor can do to "sign in" is the Admin button, which opens /login.

Admin sign-in is the e-mail login of Cloudflare Access (a one-time PIN mailed to the address).  Access protects only the /login path: it
signs the request with a JWT in the `Cf-Access-Jwt-Assertion` header.  The server checks that signature itself, not just that the header
exists (anyone who could reach the container directly could otherwise type the header), and then hands the browser its own signed session
cookie, so every other page and API call knows the admin without Access having to sit in front of the whole site.  ADMIN_EMAILS lists
the addresses that count as admins; any other address that gets through Access is still just a visitor.

Without Cloudflare Access a password (HTTP Basic, ADMIN_PASSWORD) works, and ALLOW_NO_AUTH=1 makes everyone an admin for local development.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from pathlib import Path

from fastapi import HTTPException, Request

from .config import Settings

SESSION_COOKIE = "scope_session"
SESSION_SECONDS = 30 * 24 * 3600              # an admin signs in again after this long: a month, like Cloudflare Access
MEMBER_SESSION_SECONDS = 30 * 24 * 3600        # a team member (not an admin) stays signed in this long: the pit display runs for days


class Auth:
    def __init__(self, settings: Settings, verifier=None) -> None:
        self.mode = settings.auth_mode                       # raises ConfigError when nothing is configured
        self.settings = settings
        self._verifier = verifier                             # token -> user (tests inject one)
        self._jwks = None
        self._key: bytes | None = None

    # ------------------------------------------------------------------ Cloudflare Access
    def _verify_cf(self, token: str) -> str:
        if self._verifier is not None:
            return self._verifier(token)
        import jwt                                            # PyJWT, only needed in this mode
        team = self.settings.cf_team_domain
        issuer = f"https://{team}.cloudflareaccess.com"
        if self._jwks is None:
            self._jwks = jwt.PyJWKClient(f"{issuer}/cdn-cgi/access/certs")
        key = self._jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.settings.cf_aud, issuer=issuer)
        return claims.get("email") or claims.get("common_name") or "unknown"

    def cf_identity(self, request: Request) -> str:
        """The e-mail Cloudflare Access vouches for on this request, or "" (no token, or one that does not check out)."""
        token = request.headers.get("Cf-Access-Jwt-Assertion") or request.cookies.get("CF_Authorization")
        if not token:
            return ""
        try:
            return self._verify_cf(token)
        except Exception:  # noqa - any failure to prove who you are just means you are a visitor, never a 500
            return ""

    # ------------------------------------------------------------------ our own signed session cookie
    def _secret(self) -> bytes:
        """The signing key: SESSION_SECRET, or a random one kept in the data folder (so a restart does not sign admins out)."""
        if self._key is None:
            if self.settings.session_secret:
                self._key = self.settings.session_secret.encode()
            else:
                path = Path(self.settings.data_dir) / ".session_key"
                try:
                    self._key = bytes.fromhex(path.read_text().strip())
                except (OSError, ValueError):
                    self._key = os.urandom(32)
                    try:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(self._key.hex())
                    except OSError:
                        pass                                  # read-only data folder: the key lives until the next restart
        return self._key

    def _sign(self, payload: str) -> str:
        return hmac.new(self._secret(), payload.encode(), hashlib.sha256).hexdigest()

    def make_session(self, email: str, seconds: int = SESSION_SECONDS) -> str:
        payload = base64.urlsafe_b64encode(f"{email}\n{int(time.time()) + seconds}".encode()).decode().rstrip("=")   # no "=": a plain cookie value
        return payload + "." + self._sign(payload)

    def read_session(self, token: str) -> str:
        """The e-mail in a session cookie we issued and that has not run out, else ""."""
        payload, _, sig = (token or "").partition(".")
        if not payload or not hmac.compare_digest(sig, self._sign(payload)):
            return ""
        try:
            email, _, exp = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode().partition("\n")
            return email if int(exp) >= time.time() else ""
        except Exception:  # noqa
            return ""

    # ------------------------------------------------------------------ the check
    def user(self, request: Request) -> str:
        return self.identify(request)[0]

    def require_admin(self, request: Request) -> str:
        """The person, who must be an admin: 401 for a visitor who has not signed in (the page offers the Admin button), 403 for anyone else."""
        name, admin = self.identify(request)
        if admin:
            return name
        if not name:
            raise HTTPException(401, "Only an admin can do that: use the Admin button to sign in",
                                headers={"WWW-Authenticate": 'Basic realm="Scope2429", charset="UTF-8"'} if self.mode == "password" else None)
        raise HTTPException(403, "Only an admin can do that")

    def identify(self, request: Request):
        """(name, is_admin).  A visitor who has not signed in is ("", False); this never raises."""
        if self.mode == "none":
            return "dev", True
        if self.mode == "cloudflare":
            who = self.read_session(request.cookies.get(SESSION_COOKIE, "")) or self.cf_identity(request)
            return (who, who.lower() in self.settings.admins) if who else ("", False)
        # password
        header = request.headers.get("Authorization", "")
        if header.lower().startswith("basic ") and self.settings.admin_secret:
            try:
                user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
            except Exception:  # noqa
                return "", False
            if hmac.compare_digest(password.encode(), self.settings.admin_secret.encode()):
                return user or "admin", True
        return "", False
