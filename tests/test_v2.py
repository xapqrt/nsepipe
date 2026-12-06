"""Tests for the v2 additions: tax, limit orders, special sessions, weekly identity,
fill audit, alternative-data timing, strategy switches, memory pre-filter."""
from __future__ import annotations

import copy
import datetime as dt

import numpy as np
import pandas as pd
import pytest

from conftest import real_panel_or_skip, synthetic_panel
from nsepipe.data.qa import candidate_days, missing_sessions_by_prevclose
from nsepipe.engine.backtest import Backtester
from nsepipe.engine.tax import TaxBook, fy_of, regime
from nsepipe.ledger.ledger import Ledger, fill_audit, record_fill, state_from_fills
from nsepipe.news.feeds import NewsItem
from nsepipe.news.score import relevance
from nsepipe.strategy.base import Decision, Order, PortfolioState
from nsepipe.weeks import week_key


# ------------------------------------------------------------------ tax
def test_tax_regimes_by_sale_date():
    assert regime(dt.date(2017, 6, 1)) == (0.15, 0.0, 0.0)
    assert regime(dt.date(2020, 6, 1)) == (0.15, 0.10, 100_000.0)
    assert regime(dt.date(2024, 7, 23)) == (0.20, 0.125, 125_000.0)
    assert fy_of(dt.date(2025, 3, 31)) == 2025 and fy_of(dt.date(2025, 4, 1)) == 2026


def test_tax_fifo_setoff_and_exemption():
    b = TaxBook()
    b.buy("X", 10, 100, dt.date(2023, 1, 2))
    b.buy("X", 10, 200, dt.date(2023, 2, 1))
    b.sell("X", 15, 150, dt.date(2023, 6, 1))   # FIFO: 10 @100 (+500), 5 @200 (-250) -> ST +250
    assert b.settle(2024) == pytest.approx(250 * 0.15 * 1.04)
    b2 = TaxBook()
    b2.buy("Y", 1000, 100, dt.date(2020, 1, 2))
    b2.sell("Y", 1000, 300, dt.date(2025, 6, 1))  # LT gain 2,00,000 -> taxable 75,000 at 12.5%
    assert b2.settle(2026) == pytest.approx(75_000 * 0.125 * 1.04)
    b3 = TaxBook()
    b3.buy("Z", 10, 100, dt.date(2025, 4, 2))
    b3.sell("Z", 10, 50, dt.date(2025, 5, 2))    # ST loss -500 carried
    assert b3.settle(2026) == 0.0
    b3.buy("Z", 10, 100, dt.date(2026, 4, 2))
    b3.sell("Z", 10, 200, dt.date(2026, 5, 2))   # ST gain 1000 - carried 500
    assert b3.settle(2027) == pytest.approx(500 * 0.20 * 1.04)


def test_tax_split_keeps_total_cost():
    b = TaxBook()
    b.buy("S", 10, 100, dt.date(2023, 1, 2))
    b.split("S", 0.5)  # bonus 1:1
    assert b.lots["S"][0][0] == 20 and b.lots["S"][0][1] == 50


def test_selling_strategies_pay_tax_and_sip_does_not(panel, cfg):
    res = Backtester(panel, cfg).run_many([{"name": "sip", "core": "core_sip", "play": None},
                                          {"name": "rev", "core": "core_sip", "play": "reversal_4w"}])
    assert res["sip"].meta["tax_paid"] == 0
    taxed = [t for t in res["rev"].trades if t.symbol == "TAX"]
    assert res["rev"].meta["tax_paid"] >= 0 and all(t.value <= 0 for t in taxed)


# ------------------------------------------------------------------ limit orders
def test_limit_order_lapses_on_gap_up(panel, cfg):
    bt = Backtester(panel, cfg)
    t = 400
    j = panel.col("S005")
    ref = panel.open[t, j] / 1.05  # yesterday's close 5% below today's open: gap beyond the 1% limit
    st = PortfolioState(play_cash=1e6, core_cash=0)
    trades = []
    bt._fill(Decision("x", [Order("S005", 3, "play", "buy", ref)]), st, t, "2017-01-02", trades)
    assert st.qty("S005") == 0 and not trades
    ref2 = panel.open[t, j] / 1.005  # within the limit: fills, never above the limit price
    bt._fill(Decision("x", [Order("S005", 3, "play", "buy", ref2)]), st, t, "2017-01-02", trades)
    assert st.qty("S005") == 3 and trades[0].price <= ref2 * 1.01 + 1e-9


# ------------------------------------------------------------------ special sessions
def test_prevclose_detector_finds_a_missing_session():
    rng = np.random.default_rng(0)
    days = pd.bdate_range("2024-01-01", periods=10)
    syms = [f"S{i}" for i in range(300)]
    close = 100 * np.cumprod(1 + rng.normal(0, 0.01, (11, 300)), axis=0)
    rows = []
    keep = [0, 1, 2, 3, 5, 6, 7, 8, 9, 10]  # day 4 (a "Saturday session") is missing on disk
    for k, i in enumerate(keep[:-1]):
        d = days[k] if k < len(days) else days[-1] + pd.Timedelta(days=1)
        for s, c, pc in zip(syms, close[i], close[i - 1] if i else close[0]):
            rows.append((d, s, "EQ", c, pc))
    df = pd.DataFrame(rows, columns=["date", "symbol", "series", "close", "prevclose"])
    gaps = missing_sessions_by_prevclose(df)
    assert len(gaps) == 1 and gaps[0][2] > 0.9
    assert candidate_days([(dt.date(2024, 1, 5), dt.date(2024, 1, 8), 1.0)]) == [dt.date(2024, 1, 6), dt.date(2024, 1, 7)]


# ------------------------------------------------------------------ one decision per week
def test_weekend_sessions_belong_to_next_week():
    assert week_key("2025-02-01") == week_key("2025-02-07")       # Budget Saturday -> following Friday's week
    assert week_key("2025-01-31") != week_key("2025-02-01")
    assert week_key("2026-11-08") == week_key("2026-11-13")       # Muhurat Sunday


def test_ledger_keeps_one_official_per_week(tmp_path):
    led = Ledger(tmp_path)
    base = {"orders": [], "state_before": PortfolioState().to_json(), "contribution": {"core": 500, "play": 0}}
    assert led.append_official({"asof": "2025-01-31", **base})
    assert not led.append_official({"asof": "2025-01-30", **base})
    assert led.append_official({"asof": "2025-02-01", **base})     # Saturday session starts the next week
    assert not led.append_official({"asof": "2025-02-07", **base})


# ------------------------------------------------------------------ fills
def test_fill_audit_and_state_from_real_fills(tmp_path, panel, cfg):
    led = Ledger(tmp_path)
    t = 400
    asof = str(pd.Timestamp(panel.dates[t]).date())
    fs = str(pd.Timestamp(panel.dates[t + 1]).date())
    o = panel.open[t + 1, panel.col("NIFTYBEES")]
    led.append_official({"asof": asof, "fill_session": fs, "rec_hash": "x",
                         "orders": [{"symbol": "NIFTYBEES", "qty": 2, "sleeve": "core", "reason": "r",
                                     "ref_price": float(panel.close[t, panel.col("NIFTYBEES")])}],
                         "state_before": PortfolioState(week_no=1).to_json(),
                         "contribution": {"core": 500, "play": 0}, "play_targets": [], "last_play_rebalance": None})
    record_fill(led, fs, "NIFTYBEES", 2, float(o) * 1.002)
    a = fill_audit(led, panel, cfg)
    assert a["n_matched"] == 1 and a["median_slip_vs_open_bps"] == pytest.approx(20, abs=0.5)
    st = state_from_fills(led, panel, cfg)
    assert st.holdings == {"NIFTYBEES": 2} and st.core_cash == pytest.approx(500 - 2 * o * 1.002, abs=1)
    with pytest.raises(ValueError):
        record_fill(led, fs, "NIFTYBEES", 0, 10)


# ------------------------------------------------------------------ alternative data timing
def test_alt_data_is_lagged_one_session(tmp_path):
    from nsepipe.data.store import _attach_alt_data, Panel
    d = tmp_path
    (d / "raw" / "deliv" / "2024").mkdir(parents=True)
    pd.DataFrame({"date": [pd.Timestamp("2024-01-03")], "symbol": ["A"], "series": ["EQ"], "qty": [1.0],
                  "deliv_qty": [1.0], "deliv_pct": [55.0]}).to_parquet(d / "raw" / "deliv" / "2024" / "20240103.parquet")
    (d / "raw" / "disclosures" / "insider").mkdir(parents=True)
    pd.DataFrame({"symbol": ["A"], "avail_date": [pd.Timestamp("2024-01-03")], "avail_ts": [pd.Timestamp("2024-01-03 19:00")],
                  "trade_date": [pd.Timestamp("2024-01-01")], "category": ["Promoters"], "mode": ["Market Purchase"],
                  "txn": ["Buy"], "qty": [10.0], "value": [1e6], "sec_type": ["Equity Shares"], "pct_before": [1.0],
                  "pct_after": [1.1]}).to_parquet(d / "raw" / "disclosures" / "insider" / "202401.parquet")
    dates = pd.bdate_range("2024-01-02", periods=5).values.astype("datetime64[D]")
    p = Panel(dates=dates, symbols=np.array(["A"]), open=np.ones((5, 1)), close=np.ones((5, 1)),
              prevclose=np.ones((5, 1)), value=np.ones((5, 1)), ret=np.zeros((5, 1)),
              is_eq=np.ones((5, 1), bool), is_etf=np.array([False]))
    _attach_alt_data(p, d, dates, np.array(["A"]))
    assert np.isnan(p.deliv_pct[1, 0]) and p.deliv_pct[2, 0] == 55.0     # published 3 Jan evening -> usable 4 Jan
    assert p.insider_net[1, 0] == 0 and p.insider_net[2, 0] == 1e6


# ------------------------------------------------------------------ strategy switches
def test_schedule_switch_forces_fresh_review(panel, cfg):
    days = []

    def sched(day):
        days.append(day)
        return ("core_sip", "mom_vol_adj") if len(days) < 30 else ("core_sip", "low_vol")
    r = Backtester(panel, cfg).run("core_sip", None, schedule=sched)
    used = r.meta["schedule_used"]
    k = next(i for i, u in enumerate(used) if u[2] == "low_vol")
    assert r.decisions[k]["targets"], "the new strategy must pick its own targets on the switch week"


def test_play_disabled_exits_leftover_positions(panel, cfg):
    from nsepipe.engine.viewbuilder import build_view
    from nsepipe.strategy.portfolio import decide
    st = PortfolioState(core_cash=500, holdings={"S001": 4}, sleeve={"S001": "play"})
    d = decide(build_view(panel, 400), st, cfg, "core_sip", None)
    assert any(o.symbol == "S001" and o.qty == -4 for o in d.orders)


# ------------------------------------------------------------------ news
def test_word_tickers_need_capitals():
    it = NewsItem("Crude oil prices jump on supply worries", "", "", "x", dt.datetime.now(dt.timezone.utc))
    assert relevance(it, "OIL", "Oil India Limited") < 1.0
    it2 = NewsItem("OIL shares rally after discovery", "", "", "x", dt.datetime.now(dt.timezone.utc))
    assert relevance(it2, "OIL", "Oil India Limited") == 1.0


# ------------------------------------------------------------------ memory pre-filter changes nothing
@pytest.mark.slow
def test_peak_value_prefilter_does_not_change_universe():
    from nsepipe import config as C
    from nsepipe.data.store import load_panel
    from nsepipe.engine.viewbuilder import build_view
    from nsepipe.signals.screens import UniverseSpec, universe
    a = real_panel_or_skip()
    b = load_panel(C.ROOT / "data", min_peak_value=0)
    spec = UniverseSpec.from_cfg(C.load()["universe"])
    for d in ("2014-06-27", "2018-03-29", "2022-09-30", str(pd.Timestamp(a.dates[-1]).date())):
        va, vb = build_view(a, a.day_index(d)), build_view(b, b.day_index(d))
        assert list(va.symbols[universe(va, spec)]) == list(vb.symbols[universe(vb, spec)]), d
