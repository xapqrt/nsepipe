"""Consolidated local store + in-memory Panel.

Raw per-day parquet files (written by the fetchers) are consolidated into:
  data/panel/prices.parquet   long: date, symbol, series, isin, OHLC, prevclose, volume, value
  data/panel/index.parquet    long: date, index, OHLC, pe, pb, divy
  data/panel/calendar.parquet the trading days actually observed (NSE published a bhavcopy)

`Panel` loads them into dense date x symbol matrices. Only the backtest *engine*
and the point-in-time view builder may touch a Panel; strategy code never imports
this module (enforced by import-linter + tests/test_firewall.py).
"""
from __future__ import annotations

import datetime as dt
import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)


# ----------------------------------------------------------------- consolidate
def load_symbol_changes(data_dir: Path) -> dict[str, str]:
    """old -> newest symbol, chained (A->B->C maps A and B to C)."""
    p = Path(data_dir) / "raw" / "extras" / "symbolchange.csv"
    if not p.exists():
        return {}
    raw = p.read_bytes()
    df = pd.read_csv(io.BytesIO(raw), dtype=str, encoding_errors="ignore")
    df.columns = [c.strip().upper() for c in df.columns]
    old_c = [c for c in df.columns if "OLD" in c][0]
    new_c = [c for c in df.columns if "NEW" in c][0]
    date_c = [c for c in df.columns if "DATE" in c][0]
    df["d"] = pd.to_datetime(df[date_c].str.strip(), format="%d-%b-%Y", errors="coerce")
    df = df.sort_values("d")
    m: dict[str, str] = {}
    for o, n in zip(df[old_c].str.strip(), df[new_c].str.strip()):
        if o and n and o != n:
            m[o] = n
    def resolve(s: str) -> str:
        seen = set()
        while s in m and s not in seen:
            seen.add(s)
            s = m[s]
        return s
    return {k: resolve(k) for k in m}


def consolidate(data_dir: Path, include_sme: bool = False) -> dict:
    data_dir = Path(data_dir)
    raw = data_dir / "raw"
    out = data_dir / "panel"
    out.mkdir(parents=True, exist_ok=True)
    bfiles = sorted((raw / "bhav").glob("*/*.parquet"))
    ifiles = sorted((raw / "index").glob("*/*.parquet"))
    if not bfiles:
        raise FileNotFoundError(f"no bhavcopy files under {raw/'bhav'}; run `nsepipe fetch` first")
    prices = pd.concat((pd.read_parquet(f) for f in bfiles), ignore_index=True)
    if not include_sme:
        prices = prices[~prices["series"].isin(["SM", "ST"])]
    sc = load_symbol_changes(data_dir)
    if sc:
        prices["symbol"] = prices["symbol"].map(lambda s: sc.get(s, s))
    # one row per (date, symbol): prefer EQ, then BE, then BZ
    rank = prices["series"].map({"EQ": 0, "BE": 1, "BZ": 2}).fillna(3)
    prices = (prices.assign(_r=rank).sort_values(["date", "symbol", "_r"])
              .drop_duplicates(["date", "symbol"]).drop(columns="_r"))
    prices["date"] = pd.to_datetime(prices["date"])
    for c in ("open", "high", "low", "close", "prevclose", "value", "volume"):
        prices[c] = prices[c].astype("float64")
    prices = prices.reset_index(drop=True)
    tmp = out / "prices.parquet.tmp"
    prices.to_parquet(tmp, index=False)
    tmp.replace(out / "prices.parquet")
    cal = pd.DataFrame({"date": sorted(prices["date"].unique())})
    cal.to_parquet(out / "calendar.parquet", index=False)
    idx = pd.concat((pd.read_parquet(f) for f in ifiles), ignore_index=True) if ifiles else pd.DataFrame()
    if len(idx):
        idx["date"] = pd.to_datetime(idx["date"])
        idx = idx.drop_duplicates(["date", "index"]).sort_values(["index", "date"]).reset_index(drop=True)
        idx.to_parquet(out / "index.parquet", index=False)
    info = {"rows": len(prices), "symbols": int(prices["symbol"].nunique()), "days": len(cal),
            "first": str(cal["date"].min().date()), "last": str(cal["date"].max().date()),
            "index_rows": len(idx), "symbol_changes_applied": len(sc)}
    log.info("consolidated: %s", info)
    return info


# ----------------------------------------------------------------------- Panel
@dataclass
class Panel:
    """Dense matrices, shape (n_days, n_symbols). NaN where a symbol did not trade.

    `ret` is the corporate-action-correct daily return close/prevclose - 1.
    """
    dates: np.ndarray            # datetime64[D], sorted
    symbols: np.ndarray          # str
    open: np.ndarray
    close: np.ndarray
    prevclose: np.ndarray
    value: np.ndarray            # traded value, rupees
    ret: np.ndarray
    is_eq: np.ndarray            # bool: traded in EQ series that day
    is_etf: np.ndarray           # bool per symbol (ISIN starts with INF)
    high: np.ndarray | None = None
    low: np.ndarray | None = None
    deliv_pct: np.ndarray | None = None     # delivery % of traded qty (published evening of T)
    insider_net: np.ndarray | None = None   # net insider MARKET buy value (Rs), on the day it became public
    index_close: dict[str, np.ndarray] = field(default_factory=dict)  # aligned to dates
    index_pe: dict[str, np.ndarray] = field(default_factory=dict)
    index_divy: dict[str, np.ndarray] = field(default_factory=dict)
    # corporate-action events by day index: t -> [(col, factor, dividend, gap, inferred)]
    events: dict[int, list] = field(default_factory=dict)
    sym_pos: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.sym_pos = {s: i for i, s in enumerate(self.symbols)}

    @property
    def n_days(self) -> int:
        return len(self.dates)

    def day_index(self, d: dt.date | np.datetime64 | pd.Timestamp) -> int:
        """Index of the last trading day <= d."""
        d64 = np.datetime64(pd.Timestamp(d).date(), "D")
        i = int(np.searchsorted(self.dates, d64, side="right")) - 1
        if i < 0:
            raise ValueError(f"{d} precedes the data")
        return i

    def col(self, symbol: str) -> int:
        return self.sym_pos[symbol]


def _bad_ratio_mask(ret: np.ndarray) -> np.ndarray:
    # After corporate-action adjustment, a one-day total return below -75% or above
    # +100% is almost certainly an unlisted corporate action or a bad print, not a
    # market move (circuit bands are <= 20% for non-F&O stocks). Neutralise it so a
    # single bad row cannot dominate momentum/volatility. Counted in data QA.
    return (ret < -0.75) | (ret > 1.0)


INSIDER_CATEGORIES = ("promoter", "director", "key managerial")


def insider_frame(data_dir: Path) -> pd.DataFrame:
    """Insider MARKET purchases (+) and sales (-) by promoters, promoter group,
    directors and KMP; ESOPs, pledges, gifts and inter-se transfers excluded."""
    from .disclosures import load_disclosures
    df = load_disclosures(data_dir, "insider")
    if df.empty:
        return df
    cat = df["category"].str.lower()
    keep = np.zeros(len(df), bool)
    for c in INSIDER_CATEGORIES:
        keep |= cat.str.contains(c).to_numpy()
    mode = df["mode"].str.lower()
    sign = np.where(mode.str.contains("market purchase"), 1.0, np.where(mode.str.contains("market sale"), -1.0, 0.0))
    df = df.assign(signed=sign * df["value"].fillna(0.0))
    return df[keep & (sign != 0) & df["sec_type"].str.lower().str.contains("equity")]


def _attach_alt_data(panel: Panel, data_dir: Path, dates: np.ndarray, symbols: np.ndarray) -> None:
    """Delivery % and insider net buying as dense float32 matrices aligned to the panel.
    Both are published in the EVENING (MTO files after the close, insider broadcasts
    often after 15:30), so each value is placed on the NEXT session after it became
    public. The backtest therefore never uses a number the 16:30 live run could not
    have seen."""
    from .disclosures import load_delivery_long
    sym_pos = {s: i for i, s in enumerate(symbols)}
    dl = load_delivery_long(data_dir)
    if len(dl):
        dl = dl[dl["symbol"].isin(sym_pos)]
        dl = dl.sort_values("series").drop_duplicates(["date", "symbol"])  # EQ before BE
        di = np.searchsorted(dates, dl["date"].values.astype("datetime64[D]"))
        ok = (di < len(dates)) & (dates[np.minimum(di, len(dates) - 1)] == dl["date"].values.astype("datetime64[D]"))
        m = np.full((len(dates), len(symbols)), np.nan, dtype="float32")
        nxt = di[ok] + 1  # usable from the next session
        keep = nxt < len(dates)
        m[nxt[keep], dl["symbol"].map(sym_pos).values[ok][keep]] = dl["deliv_pct"].values[ok][keep]
        panel.deliv_pct = m
    ins = insider_frame(data_dir)
    if len(ins):
        ins = ins[ins["symbol"].isin(sym_pos)]
        # first session STRICTLY after the public date (broadcasts land after the close)
        di = np.searchsorted(dates, ins["avail_date"].values.astype("datetime64[D]"), side="right")
        ok = di < len(dates)
        m = np.zeros((len(dates), len(symbols)), dtype="float32")
        np.add.at(m, (di[ok], ins["symbol"].map(sym_pos).values[ok]), ins["signed"].values[ok].astype("float32"))
        panel.insider_net = m


_CACHE_ARRAYS = ("open", "close", "prevclose", "value", "ret", "is_eq", "is_etf", "deliv_pct", "insider_net")


def _cache_key(data_dir: Path, start, min_peak_value) -> str:
    """Changes whenever any input file or the panel-building code changes."""
    import hashlib
    h = hashlib.sha256(f"{start}|{min_peak_value}".encode())
    src = Path(__file__).resolve().parent
    for f in (src / "store.py", src / "corpactions.py", src / "disclosures.py"):
        h.update(f.read_bytes())
    inputs = [data_dir / "panel" / "prices.parquet", data_dir / "panel" / "index.parquet",
              data_dir / "raw" / "extras" / "symbolchange.csv"]
    inputs += sorted((data_dir / "raw" / "extras" / "corpactions").glob("*.json"))
    inputs += sorted((data_dir / "raw" / "disclosures" / "insider").glob("*.parquet"))
    for f in inputs:
        if f.exists():
            st = f.stat()
            h.update(f"{f.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    dl = data_dir / "raw" / "deliv"
    if dl.exists():
        days = sorted(dl.glob("*/*.parquet"))
        h.update(f"deliv:{len(days)}:{days[-1].name if days else ''}".encode())
    return h.hexdigest()[:20]


def save_panel_cache(panel: Panel, data_dir: Path, key: str) -> Path:
    """Write the panel as .npy files so later loads memory-map instead of rebuilding."""
    import json
    import shutil
    root = Path(data_dir) / "cache" / "panel"
    out = root / key
    tmp = root / f".{key}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name in _CACHE_ARRAYS:
        a = getattr(panel, name)
        if a is not None:
            np.save(tmp / f"{name}.npy", np.asarray(a))
    np.save(tmp / "dates.npy", panel.dates.astype("datetime64[D]"))
    np.save(tmp / "symbols.npy", panel.symbols.astype(str))
    meta = {"index": {}, "events": {str(k): v for k, v in panel.events.items()}}
    for kind in ("index_close", "index_pe", "index_divy"):
        for nm, arr in getattr(panel, kind).items():
            fn = f"{kind}__{nm.replace(' ', '_')}.npy"
            np.save(tmp / fn, np.asarray(arr))
            meta["index"].setdefault(kind, {})[nm] = fn
    (tmp / "meta.json").write_text(json.dumps(meta))
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)  # atomic publish
    for old in root.iterdir():  # keep only the newest cache
        if old.is_dir() and old.name not in (key,) and not old.name.startswith("."):
            shutil.rmtree(old, ignore_errors=True)
    return out


def load_panel_cache(data_dir: Path, key: str) -> Panel | None:
    import json
    d = Path(data_dir) / "cache" / "panel" / key
    if not (d / "meta.json").exists():
        return None
    meta = json.loads((d / "meta.json").read_text())
    arr = {n: (np.load(d / f"{n}.npy", mmap_mode="r") if (d / f"{n}.npy").exists() else None) for n in _CACHE_ARRAYS}
    p = Panel(dates=np.load(d / "dates.npy"), symbols=np.load(d / "symbols.npy"),
              open=arr["open"], close=arr["close"], prevclose=arr["prevclose"], value=arr["value"], ret=arr["ret"],
              is_eq=arr["is_eq"], is_etf=np.asarray(arr["is_etf"]), deliv_pct=arr["deliv_pct"],
              insider_net=arr["insider_net"],
              events={int(k): [tuple(e) for e in v] for k, v in meta["events"].items()})
    for kind, m in meta["index"].items():
        setattr(p, kind, {nm: np.load(d / fn) for nm, fn in m.items()})
    return p


def load_panel(data_dir: Path, start: str | None = None, min_peak_value: float = 1e7,
               use_cache: bool = True) -> Panel:
    """Load the panel; with use_cache, memory-map a pre-built copy when the inputs are
    unchanged (the always-on worker keeps it warm), else build and cache it."""
    data_dir = Path(data_dir)
    if use_cache and (data_dir / "panel" / "prices.parquet").exists():
        try:
            key = _cache_key(data_dir, start, min_peak_value)
            cached = load_panel_cache(data_dir, key)
            if cached is not None:
                return cached
            p = _build_panel(data_dir, start, min_peak_value)
            save_panel_cache(p, data_dir, key)
            return p
        except OSError as e:  # disk full etc.: never fail a run because of the cache
            log.warning("panel cache unavailable (%s); building in memory", e)
    return _build_panel(data_dir, start, min_peak_value)


def _build_panel(data_dir: Path, start: str | None = None, min_peak_value: float = 1e7) -> Panel:
    data_dir = Path(data_dir)
    pp = data_dir / "panel" / "prices.parquet"
    if not pp.exists():
        consolidate(data_dir)
    df = pd.read_parquet(pp, columns=["date", "symbol", "series", "isin", "open", "close", "prevclose", "value"])
    if start:
        df = df[df["date"] >= pd.Timestamp(start)]
    # Memory: drop symbols that never traded Rs 1 crore in a single day. Such a stock
    # can never enter a top-100 universe ranked by 126-day MEDIAN traded value
    # (median <= max), so results are unchanged (tests/test_components.py proves it
    # on sample dates). ETFs are always kept.
    if min_peak_value:
        peak = df.groupby("symbol")["value"].max()
        etf = df.drop_duplicates("symbol").set_index("symbol")["isin"].astype(str).str.startswith("INF")
        keep_syms = set(peak[peak >= min_peak_value].index) | set(etf[etf].index)
        df = df[df["symbol"].isin(keep_syms)]
    df["date"] = df["date"].values.astype("datetime64[D]")
    dates = np.array(sorted(df["date"].unique()), dtype="datetime64[D]")
    symbols = np.array(sorted(df["symbol"].unique()))
    di = np.searchsorted(dates, df["date"].values)
    si = np.searchsorted(symbols, df["symbol"].values)
    shape = (len(dates), len(symbols))

    def mat(col: str) -> np.ndarray:
        m = np.full(shape, np.nan)
        m[di, si] = df[col].to_numpy(dtype="float64")
        return m

    close, prev, opn = mat("close"), mat("prevclose"), mat("open")
    value = mat("value").astype("float32")
    from .corpactions import build_adjustments, load_events
    events = load_events(data_dir, load_symbol_changes(data_dir))
    adj = build_adjustments(dates, symbols, opn, close, prev, events)
    F, D, G = adj["factor"], adj["dividend"], adj["gap"]
    # total return of one pre-event share: new shares (1/F) at close + cash (dividend, demerger gap)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret = (close / F + D + G) / prev - 1.0
    ret[_bad_ratio_mask(ret)] = np.nan
    ev_idx = np.argwhere((F != 1.0) | (D != 0) | (G != 0))
    ev_by_day: dict[int, list] = {}
    for i, j in ev_idx:
        ev_by_day.setdefault(int(i), []).append((int(j), float(F[i, j]), float(D[i, j]), float(G[i, j]),
                                                 bool(adj["inferred"][i, j])))
    del F, D, G, adj
    is_eq = np.zeros(shape, dtype=bool)
    is_eq[di, si] = (df["series"].values == "EQ")
    isin_first = df.drop_duplicates("symbol", keep="last").set_index("symbol")["isin"].astype(str)
    is_etf = np.array([isin_first.get(s, "").startswith("INF") for s in symbols])
    panel = Panel(dates=dates, symbols=symbols, open=opn, close=close, prevclose=prev, value=value, ret=ret,
                  is_eq=is_eq, is_etf=is_etf, events=ev_by_day)
    _attach_alt_data(panel, data_dir, dates, symbols)
    ip = data_dir / "panel" / "index.parquet"
    if ip.exists():
        idx = pd.read_parquet(ip)
        idx["date"] = idx["date"].values.astype("datetime64[D]")
        for name in ("Nifty 50", "Nifty 500", "Nifty 100", "Nifty Next 50", "India VIX", "Nifty Midcap 100"):
            sub = idx[idx["index"] == name]
            if sub.empty:
                continue
            s = sub.set_index("date")
            al = lambda c: s[c].reindex(dates).to_numpy(dtype="float64")
            panel.index_close[name] = al("close")
            panel.index_pe[name] = al("pe")
            panel.index_divy[name] = al("divy")
    return panel
