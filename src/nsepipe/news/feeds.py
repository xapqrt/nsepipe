"""Free Indian-market news feeds (RSS). Nothing here is used by the backtest
(there is no free point-in-time news archive), so news can only *demote* a play
pick in the live report -- it never adds a position on its own.
"""
from __future__ import annotations

import calendar
import datetime as dt
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass

import feedparser

from ..data.http import get

log = logging.getLogger(__name__)


@dataclass
class NewsItem:
    title: str
    summary: str
    link: str
    source: str
    published: dt.datetime  # UTC
    query: str = ""

    def key(self) -> str:
        return re.sub(r"\W+", "", self.title.lower())[:120]


def _strip(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def parse_feed(raw: bytes, source: str, query: str = "") -> list[NewsItem]:
    fp = feedparser.parse(raw)
    out = []
    for e in fp.entries:
        ts = e.get("published_parsed") or e.get("updated_parsed")
        pub = dt.datetime.fromtimestamp(calendar.timegm(ts), dt.timezone.utc) if ts else dt.datetime.now(dt.timezone.utc)
        out.append(NewsItem(title=_strip(e.get("title", "")), summary=_strip(e.get("summary", ""))[:500],
                            link=e.get("link", ""), source=source, published=pub, query=query))
    return out


def google_news_url(query: str) -> str:
    q = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def fetch_all(feeds: list[str], company_queries: dict[str, str], max_age_hours: float = 96,
              delay: float = 0.3) -> list[NewsItem]:
    items: list[NewsItem] = []
    for url in feeds:
        try:
            raw = get(url, retries=1)
            if raw:
                items += parse_feed(raw, urllib.parse.urlparse(url).netloc)
        except Exception as e:
            log.warning("feed %s failed: %s", url, e)
    for sym, q in company_queries.items():
        try:
            raw = get(google_news_url(q), retries=1)
            if raw:
                items += parse_feed(raw, "news.google.com", query=sym)
            time.sleep(delay)
        except Exception as e:
            log.warning("google news %s failed: %s", sym, e)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=max_age_hours)
    seen, uniq = set(), []
    for it in sorted(items, key=lambda x: x.published, reverse=True):
        if it.published < cutoff or it.key() in seen:
            continue
        seen.add(it.key())
        uniq.append(it)
    return uniq
