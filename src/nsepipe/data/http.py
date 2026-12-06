"""Polite HTTP layer shared by every fetcher.

- Browser-like headers (NSE archives reject bare python UAs).
- Retries with exponential backoff on 429/5xx/connection errors.
- 404 is a *normal* answer (holiday / not yet published) and returns None.
- Honors REQUESTS_CA_BUNDLE / HTTPS_PROXY from the environment.
- Optional curl_cffi browser impersonation for www.nseindia.com/api (anti-bot).
"""
from __future__ import annotations

import logging
import random
import threading
import time

import requests

log = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

_local = threading.local()


def _session() -> requests.Session:
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers.update(HEADERS)
        _local.session = s
    return s


class FetchError(RuntimeError):
    pass


def get(url: str, *, timeout: float = 30.0, retries: int = 4, min_delay: float = 0.0,
        session: requests.Session | None = None) -> bytes | None:
    """GET a URL. Returns bytes, None on 404, raises FetchError after retries."""
    s = session or _session()
    last: Exception | None = None
    for attempt in range(retries + 1):
        if min_delay:
            time.sleep(min_delay)
        try:
            r = s.get(url, timeout=timeout)
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                ct = r.headers.get("content-type", "")
                # NSE serves an HTML "not found" page with 200 on some paths.
                if "text/html" in ct and not url.endswith((".html", ".htm", "/")) and b"<html" in r.content[:500].lower():
                    return None
                return r.content
            if r.status_code in (403,):
                # archives.nseindia.com returns 403 for some old paths; treat as missing.
                return None
            last = FetchError(f"HTTP {r.status_code} for {url}")
        except requests.RequestException as e:  # connection reset, timeout...
            last = e
        sleep = min(60.0, (2 ** attempt) + random.random())
        log.debug("retry %s in %.1fs (%s)", url, sleep, last)
        time.sleep(sleep)
    raise FetchError(f"giving up on {url}: {last}")


def get_nse_api(url: str, *, timeout: float = 20.0) -> bytes | None:
    """www.nseindia.com/api/* needs cookies from the homepage and a browser TLS
    fingerprint. Uses curl_cffi if available; returns None if NSE refuses."""
    try:
        from curl_cffi import requests as creq  # type: ignore
    except Exception:  # pragma: no cover
        creq = None
    try:
        if creq is not None:
            s = creq.Session(impersonate="chrome")
        else:
            s = requests.Session()
            s.headers.update(HEADERS)
        s.get("https://www.nseindia.com/", timeout=timeout)
        r = s.get(url, timeout=timeout)
        if r.status_code == 200:
            return r.content
        log.warning("NSE API %s -> HTTP %s", url, r.status_code)
    except Exception as e:  # network blocked, anti-bot, etc.
        log.warning("NSE API %s failed: %s", url, e)
    return None
