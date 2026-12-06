"""Relevance + sentiment scoring for headlines.

Default scorer: a finance lexicon tuned for Indian market headlines (Loughran-
McDonald style polarity words + India-specific red flags such as SEBI orders,
promoter pledges, ED/IT raids, auditor resignations). Deterministic, CPU-only.
Optional: ProsusAI/finbert when `transformers` and `torch` are installed
(`pip install .[finbert]`); the lexicon still supplies the red-flag override.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass

from .feeds import NewsItem

POS = {
    "surge", "surges", "soar", "soars", "jump", "jumps", "rally", "rallies", "gain", "gains", "rise", "rises",
    "upgrade", "upgrades", "upgraded", "beat", "beats", "record", "profit", "profits", "growth", "strong",
    "outperform", "buy", "bullish", "win", "wins", "bags", "order", "orders", "expansion", "dividend",
    "buyback", "bonus", "approval", "approves", "acquire", "acquires", "robust", "higher", "high",
    "upbeat", "boost", "boosts", "accumulate", "overweight", "target raised", "raises",
}
NEG = {
    "plunge", "plunges", "slump", "slumps", "fall", "falls", "drop", "drops", "crash", "crashes", "tank",
    "tanks", "decline", "declines", "downgrade", "downgrades", "downgraded", "miss", "misses", "loss",
    "losses", "weak", "sell", "bearish", "cut", "cuts", "lower", "low", "slowdown", "concern", "concerns",
    "warning", "underperform", "underweight", "probe", "penalty", "fine", "fined", "lawsuit", "delay",
    "delays", "halt", "halts", "strike", "recall", "exit", "exits", "target cut", "slashes",
}
RED_FLAGS = {  # severe, company-specific events: each one drags the score hard
    "fraud", "scam", "sebi order", "sebi bans", "sebi ban", "barred", "raid", "raids", "ed raid",
    "default", "defaults", "insolvency", "nclt admits", "bankruptcy", "auditor resigns", "auditor resignation",
    "promoter pledge", "pledged shares", "forensic audit", "whistleblower", "accounting irregularit",
    "trading suspended", "arrested", "money laundering", "show cause", "sebi bars", "banned", "it searches",
    "income tax searches", "downgrade to junk",
}

# Tickers that are also market vocabulary ("NSE/BSE", "MCX gold") count only via the full company name.
MARKET_TERM_TICKERS = {"bse", "nse", "mcx", "cdsl", "nsdl", "lic", "irctc"}
COMMON_WORD_TICKERS = {"oil", "idea", "sail", "gail", "bank", "gold", "ioc", "tata", "star", "ice", "jet", "trent",
                       "hind", "orient", "titan", "cipla", "info", "sun", "power", "page", "polo", "bliss", "dish",
                       "zee", "indigo", "ambuja", "havells", "glance", "kaya", "delta", "alpha", "beta", "focus"}
_WORD = re.compile(r"[a-z][a-z\-']+")
# Word-boundary matching matters: a plain substring test flags "ban" inside "bank".
_RED_RE = re.compile(r"\b(?:" + "|".join(re.escape(f) for f in sorted(RED_FLAGS, key=len, reverse=True)) + r")\w*",
                     re.I)
_PHRASE = {w: re.compile(r"\b" + re.escape(w) + r"\b") for w in POS | NEG if " " in w}


@dataclass
class Scored:
    item: NewsItem
    symbol: str
    relevance: float
    sentiment: float
    red_flag: bool
    weight: float


def lexicon_sentiment(text: str) -> tuple[float, bool]:
    t = text.lower()
    words = _WORD.findall(t)
    p = sum(w in POS for w in words) + sum(bool(_PHRASE[ph].search(t)) for ph in POS if " " in ph)
    n = sum(w in NEG for w in words) + sum(bool(_PHRASE[ph].search(t)) for ph in NEG if " " in ph)
    red = bool(_RED_RE.search(t))
    s = (p - n) / max(1, p + n)
    if red:
        s = min(s, 0.0) - 1.0
    return max(-1.0, min(1.0, s)), red


_finbert = None


def _finbert_pipe():
    global _finbert
    if _finbert is None:
        try:
            from transformers import pipeline  # type: ignore
            _finbert = pipeline("text-classification", model="ProsusAI/finbert", device=-1)
        except Exception:
            _finbert = False
    return _finbert or None


def finbert_sentiment(texts: list[str]) -> list[float] | None:
    pipe = _finbert_pipe()
    if pipe is None:
        return None
    out = []
    for r in pipe(texts, truncation=True, batch_size=16):
        lab = r["label"].lower()
        out.append(r["score"] if lab == "positive" else -r["score"] if lab == "negative" else 0.0)
    return out


def relevance(item: NewsItem, symbol: str, name: str) -> float:
    text = f"{item.title} {item.summary}".lower()
    if item.query == symbol:
        base = 0.6  # Google News returned it for this company's query
    else:
        base = 0.0
    # tickers that are ordinary words (OIL, IDEA, SAIL...) only count when written in capitals
    raw = f"{item.title} {item.summary}"
    if symbol.lower() in MARKET_TERM_TICKERS:
        # bare "BSE"/"NSE" is market vocabulary; only "BSE Ltd", "BSE shares", "BSE stock" etc. name the company
        if re.search(rf"\b{re.escape(symbol)}\b\.?\s+(ltd|limited|shares?|stock|share price|q[1-4]|results)\b",
                     raw, flags=re.I):
            return 1.0
    elif symbol.lower() in COMMON_WORD_TICKERS or len(symbol) <= 3:
        if re.search(rf"\b{re.escape(symbol)}\b", raw):
            return 1.0
    elif re.search(rf"\b{re.escape(symbol.lower())}\b", text):
        return 1.0
    core = re.sub(r"\b(limited|ltd|india|industries|the|and|of|co|company|corporation|corp)\b\.?", " ",
                  name.lower())
    toks = [w for w in _WORD.findall(core) if len(w) > 2]
    distinctive = len(toks) >= 2 or (len(toks) == 1 and len(toks[0]) >= 5 and toks[0] not in COMMON_WORD_TICKERS)
    flat = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", text))
    if toks and distinctive and re.search(r"\b" + re.escape(" ".join(toks)) + r"\b", flat):
        return 1.0
    # A single leading word ("Oracle", "Mahindra", "Tata", "Adani") is shared by whole business groups
    # and foreign namesakes, so it only counts when Google News returned the item for THIS company.
    if (item.query == symbol and toks and len(toks[0]) >= 5 and toks[0] not in COMMON_WORD_TICKERS
            and re.search(rf"\b{re.escape(toks[0])}\b", text)):
        return max(base, 0.7)
    return base if base and toks and any(t in text for t in toks) else 0.0


def score_symbols(items: list[NewsItem], names: dict[str, str], half_life_h: float = 48.0,
                  use_finbert: str | bool = "auto") -> tuple[dict[str, float], list[Scored]]:
    now = dt.datetime.now(dt.timezone.utc)
    pairs = []
    from ..security import sanitize_untrusted_text
    for it in items:
        it.title, _ = sanitize_untrusted_text(it.title, max_len=300)
        it.summary, _ = sanitize_untrusted_text(it.summary, max_len=500)
        for sym, nm in names.items():
            r = relevance(it, sym, nm)
            if r >= 0.6:
                pairs.append((it, sym, r))
    lex = [lexicon_sentiment(f"{it.title}. {it.summary}") for it, _, _ in pairs]
    fb = None
    if use_finbert in (True, "auto", "true") and pairs:
        fb = finbert_sentiment([it.title for it, _, _ in pairs])
    scored = []
    for k, (it, sym, r) in enumerate(pairs):
        s, red = lex[k]
        if fb is not None and not red:
            s = 0.5 * s + 0.5 * fb[k]
        age = max(0.0, (now - it.published).total_seconds() / 3600)
        w = r * math.pow(0.5, age / half_life_h)
        scored.append(Scored(it, sym, r, s, red, w))
    agg: dict[str, float] = {}
    for sym in names:
        ss = [x for x in scored if x.symbol == sym]
        tw = sum(x.weight for x in ss)
        agg[sym] = sum(x.weight * x.sentiment for x in ss) / tw if tw > 0 else 0.0
    return agg, scored
