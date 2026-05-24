"""Cookie loading + session factories for Gradescope.

Two modes:
 - Chrome (default): scans Chrome profiles, decrypts cookies via Keychain.
 - Manual: paste a `Copy as cURL` from any browser's DevTools; cookies cached in .cookies.txt.

Set `GRADESCOPE_BROWSER=chrome|manual` to force one, otherwise Chrome → manual fallback.
"""

import os
import re
import sqlite3
from http.cookiejar import Cookie, CookieJar
from pathlib import Path

import browser_cookie3
import httpx
import requests

CHROME_ROOT = Path.home() / "Library/Application Support/Google/Chrome"
COOKIES_CACHE = Path(__file__).parent / ".cookies.txt"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
HTML_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


def _find_chrome_profile() -> Path | None:
    if not CHROME_ROOT.exists():
        return None
    for profile in sorted(p for p in CHROME_ROOT.iterdir() if (p / "Cookies").exists()):
        cookies_db = profile / "Cookies"
        try:
            conn = sqlite3.connect(f"file:{cookies_db}?mode=ro&immutable=1", uri=True)
            (count,) = conn.execute(
                "SELECT COUNT(*) FROM cookies WHERE host_key LIKE '%gradescope%'"
            ).fetchone()
            conn.close()
        except sqlite3.Error:
            continue
        if count:
            print(f"using chrome profile: {profile.name} ({count} gradescope cookies)")
            return cookies_db
    return None


def _load_from_chrome() -> CookieJar | None:
    profile = _find_chrome_profile()
    if profile is None:
        return None
    return browser_cookie3.chrome(domain_name="gradescope.com", cookie_file=str(profile))


def _parse_cookie_text(text: str) -> dict[str, str]:
    """Pull a Cookie header out of a curl command (or accept raw 'k=v; k=v')."""
    for pat in (r"-H\s+['\"]?cookie:\s*([^'\"\n]+)", r"-b\s+['\"]([^'\"]+)"):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            text = m.group(1)
            break
    cookies: dict[str, str] = {}
    for pair in text.split(";"):
        k, sep, v = pair.strip().partition("=")
        k = k.strip()
        if sep and k and not k.startswith("-"):
            cookies[k] = v.strip()
    return cookies


def _dict_to_jar(d: dict[str, str]) -> CookieJar:
    jar = CookieJar()
    for name, value in d.items():
        jar.set_cookie(
            Cookie(
                version=0, name=name, value=value,
                port=None, port_specified=False,
                domain=".gradescope.com", domain_specified=True, domain_initial_dot=True,
                path="/", path_specified=True,
                secure=True, expires=None, discard=False,
                comment=None, comment_url=None, rest={}, rfc2109=False,
            )
        )
    return jar


def _load_from_manual() -> CookieJar:
    if COOKIES_CACHE.exists():
        cookies = _parse_cookie_text(COOKIES_CACHE.read_text())
        if cookies:
            print(f"using manual cookies ({len(cookies)} from {COOKIES_CACHE.name})")
            return _dict_to_jar(cookies)

    raise RuntimeError(
        "Manual cookie mode — no cookies found.\n\n"
        "  1. Open https://www.gradescope.com/ in your browser (logged in).\n"
        "  2. DevTools → Network tab → reload the page.\n"
        "  3. Right-click the first 'gradescope.com' request → Copy → Copy as cURL.\n"
        f"  4. Paste it into:  {COOKIES_CACHE}\n"
        "  5. Save the file and re-run.\n\n"
        "To refresh later, just overwrite that file."
    )


def _load_cookies() -> CookieJar:
    choice = os.environ.get("GRADESCOPE_BROWSER", "").strip().lower()
    if choice == "manual":
        return _load_from_manual()
    if choice == "chrome":
        cj = _load_from_chrome()
        if cj is None:
            raise RuntimeError("No Chrome profile has gradescope.com cookies — log in first.")
        return cj
    cj = _load_from_chrome()
    if cj is not None:
        return cj
    print("chrome cookies unavailable, falling back to manual mode")
    return _load_from_manual()


def get_session() -> requests.Session:
    """Sync requests.Session with browser cookies + headers."""
    session = requests.Session()
    session.cookies.update(_load_cookies())
    session.headers.update({"Accept": HTML_ACCEPT, "User-Agent": USER_AGENT})
    return session


def get_async_client(**kwargs) -> httpx.AsyncClient:
    """httpx.AsyncClient sharing the same cookies/headers."""
    return httpx.AsyncClient(
        base_url="https://www.gradescope.com",
        cookies=_load_cookies(),
        headers={"Accept": HTML_ACCEPT, "User-Agent": USER_AGENT},
        follow_redirects=True,
        timeout=60.0,
        **kwargs,
    )
