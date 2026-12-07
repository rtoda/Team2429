"""Sign-in through Cloudflare Access (the team portal's e-mailed one-time code), shared in spirit with scope2429_web and the portal.

Cloudflare Access sits in front of the site and asks for a one-time code sent to the member's e-mail.  Every request it lets through
carries a token signed by Cloudflare (header Cf-Access-Jwt-Assertion, cookie CF_Authorization) that names the e-mail.  This module
checks that signature, so a request that skipped Cloudflare (someone on the server's network going straight to the port) proves
nothing, and turns the e-mail into a level:

    admin   the address is in ADMIN_EMAILS
    team    the address ends in @ALLOWED_DOMAIN, or is in EXTRA_EMAILS (or ADMIN_EMAILS)
    ""      anything else, or no valid token

The same file is copied into gear_web/ and scout_web/ (each app is its own Docker build); keep the two copies the same.
"""
from __future__ import annotations

from typing import Callable


def email_set(text: str) -> frozenset[str]:
    return frozenset(x.strip().lower() for x in (text or "").replace(";", ",").split(",") if x.strip())


class Access:
    def __init__(self, team_domain: str, aud: str, allowed_domain: str = "", extra_emails: str = "", admin_emails: str = "",
                 verifier: Callable[[str], str] | None = None) -> None:
        self.team, self.aud = (team_domain or "").strip(), (aud or "").strip()
        self.domain = (allowed_domain or "").strip().lower().lstrip("@")
        self.extra, self.admins = email_set(extra_emails), email_set(admin_emails)
        self._verifier, self._jwks = verifier, None

    @property
    def enabled(self) -> bool:
        return bool(self.team and self.aud)

    def email(self, headers, cookies) -> str:
        """The e-mail Cloudflare vouches for on this request, lower-case, or "" (no token, or one that does not check out)."""
        token = headers.get("Cf-Access-Jwt-Assertion") or cookies.get("CF_Authorization")
        if not token:
            return ""
        try:
            return (self._verify(token) or "").strip().lower()
        except Exception:  # noqa - any failure to prove who you are means "not signed in", never a 500
            return ""

    def _verify(self, token: str) -> str:
        if self._verifier is not None:
            return self._verifier(token)
        import jwt                                            # PyJWT
        issuer = f"https://{self.team}.cloudflareaccess.com"
        if self._jwks is None:
            self._jwks = jwt.PyJWKClient(f"{issuer}/cdn-cgi/access/certs")
        key = self._jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.aud, issuer=issuer)
        return claims.get("email") or ""

    def level(self, email: str) -> str:
        if not email:
            return ""
        if email in self.admins:
            return "admin"
        if (self.domain and email.endswith("@" + self.domain)) or email in self.extra:
            return "team"
        return ""


def cross_site(method: str, headers) -> bool:
    """A request that changes something and was sent by another web site's page (a forged request, "CSRF").

    With Cloudflare sign-in the browser proves who you are with a cookie, which it also attaches to requests another site's page
    makes.  Browsers say where a request came from: Sec-Fetch-Site (all current ones), or Origin on older ones.  Anything that is
    not a browser (the GPU worker, curl, the tests) sends neither and is judged by its sign-in alone, as before."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    site = headers.get("sec-fetch-site")
    if site:
        return site not in ("same-origin", "none")
    origin = headers.get("origin")
    if origin:
        return origin.split("://", 1)[-1].lower() != (headers.get("host") or "").lower()
    return False
