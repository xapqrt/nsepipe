"""Unit and property tests for everything outside the firewall proofs."""
from __future__ import annotations

import copy
import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as hs

from conftest import synthetic_panel
from nsepipe import metrics as M
from nsepipe.data.corpactions import build_adjustments, infer_split_factor, parse_subject
from nsepipe.engine.backtest import Backtester, decision_days
from nsepipe.engine.costs import CostModel
from nsepipe.engine.viewbuilder import build_view
from nsepipe.ledger.ledger import Ledger, self_review
from nsepipe.news.score import lexicon_sentiment, relevance
from nsepipe.news.feeds import NewsItem
from nsepipe.signals import indicators as ind
from nsepipe.strategy.base import PortfolioState
from nsepipe.strategy.core import etf_units
from nsepipe.strategy.portfolio import decide, holdings_value


# ------------------------------------------------------------------ indicators
@pytest.fixture(scope="module")
def series():
    rng = np.random.default_rng(3)
    return 100 * np.cumprod(1 + rng.normal(0.0005, 0.015, 600))


def test_indicators_match_talib(series):
    talib = pytest.importorskip("talib")
    np.testing.assert_allclose(ind.rsi(series, 14)[20:], talib.RSI(series, 14)[20:], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(ind.ema(series, 20)[30:], talib.EMA(series, 20)[30:], rtol=1e-9)
    np.testing.assert_allclose(ind.sma(series, 50)[60:], talib.SMA(series, 50)[60:], rtol=1e-9)
    m, s, h = ind.macd(series)
    tm, ts, th = talib.MACD(series, 12, 26, 9)
    ok = ~np.isnan(ts)
    np.testing.assert_allclose(m[ok], tm[ok], rtol=1e-7, atol=1e-7)
    np.testing.assert_allclose(s[ok], ts[ok], rtol=1e-7, atol=1e-7)


def test_indicators_are_causal(series):
    """Appending future values never changes past indicator values."""
    for fn in (lambda x: ind.rsi(x), lambda x: ind.ema(x, 20), lambda x: ind.sma(x, 10),
               lambda x: ind.macd(x)[2]):
        a = fn(series[:400])
        b = fn(series)[:400]
        np.testing.assert_allclose(a, b, equal_nan=True)


def test_vectorised_matches_columnwise(series):
    mat = np.column_stack([series, series[::-1].copy(), series * 2])
    np.testing.assert_allclose(ind.sma(mat, 20)[:, 1], ind.sma(mat[:, 1], 20), equal_nan=True)
    assert ind.total_return(mat, 252, 21).shape == (3,)
    hi, lo, pos = ind.range_52w(mat)
    assert np.all((pos >= 0) & (pos <= 1))


# ------------------------------------------------------------------ costs
def test_zerodha_delivery_costs():
    c = CostModel()
    buy = c.charges("BUY", 10_000, False)
    # STT 10 + exch 0.307 + SEBI 0.01 + stamp 1.5 + GST 18% of (0.307+0.01)
    assert buy == pytest.approx(10 + 0.307 + 0.01 + 1.5 + 0.18 * 0.317, abs=0.01)
    sell = c.charges("SELL", 10_000, False)
    assert sell == pytest.approx(10 + 0.307 + 0.01 + 13 + 0.18 * (0.317 + 13), abs=0.01)
    assert c.charges("SELL", 500, False) > 15.34  # DP charge dominates small exits
    assert c.charges("SELL", 500, False, first_sell_of_scrip_today=False) < 1
    assert c.charges("BUY", 300, True) < 0.1     # ETF purchase: no STT
    assert c.charges("BUY", 0, False) == 0


# ------------------------------------------------------------------ corporate actions
@pytest.mark.parametrize("subject,factor,div", [
    ("Bonus 1:1", 0.5, 0), (" Bonus 1:2", 2 / 3, 0), ("Bonus 3:1", 0.25, 0),
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", 0.2, 0),
    (" Fv Splt Frm Rs 10 To Re 1", 0.1, 0),
    ("Bonus 1:1 And Face Value Split Rs.10/- To Rs.5/- Per Share", 0.25, 0),
    ("Annual General Meeting / Dividend - Rs 3/- Per Share / Bonus - 1:2", 2 / 3, 3),
    ("Interim Dividend - Rs 13/- Per Share (Purpose Revised)", 1, 13),
    ("Final Dividend - Rs 5 Per Share And Special Dividend - Rs 10 Per Share", 1, 15),
    ("Annual General Meeting/Dividend- Re 0.50 Per Share", 1, 0.5),
    ("Extra Ordinary General Meeting", 1, 0), ("Buyback", 1, 0),
])
def test_parse_corporate_action_subjects(subject, factor, div):
    ev = parse_subject(subject, 10)
    assert ev["factor"] == pytest.approx(factor)
    assert ev["dividend"] == pytest.approx(div)


def test_rights_and_demerger_parse():
    ev = parse_subject("Rights 1:15 @ Premium Rs 1247/-", 10)
    assert ev["rights"] == (1, 15, 1257.0)
    assert parse_subject("Scheme Of Arrangement Cum Demerger")["demerger"]


def test_split_inference_ignores_real_crashes():
    assert infer_split_factor(0.5) == 0.5 and infer_split_factor(0.1) == 0.1
    assert infer_split_factor(0.663) is None  # ZEEL-style one-day crash, not a bonus
    assert infer_split_factor(0.44) is None   # Yes Bank-style crash
    assert infer_split_factor(0.9) is None


def test_bonus_conserves_value_in_returns_and_holdings(cfg):
    p = synthetic_panel(400, 30, seed=11)
    j = p.col("S002")
    t = 300
    # simulate a 1:1 bonus on day t: raw prices halve from t on, prevclose stays raw
    p.close[t:, j] /= 2
    p.open[t:, j] /= 2
    p.prevclose[t + 1:, j] /= 2
    ev = pd.DataFrame([{"symbol": "S002", "exdate": pd.Timestamp(p.dates[t]), "factor": 0.5, "dividend": 4.0,
                        "demerger": False, "r_new": 0, "r_old": 0, "r_price": 0.0}])
    adj = build_adjustments(p.dates, p.symbols, p.open, p.close, p.prevclose, ev)
    r = (p.close / adj["factor"] + adj["dividend"] + adj["gap"]) / p.prevclose - 1
    assert abs(r[t, j]) < 0.2  # no fake -50% day
    assert adj["dividend"][t, j] == 4.0
    # holdings: 7 shares -> 14 shares + dividend cash 28
    bt = Backtester(p, cfg)
    p.events = {t: [(j, 0.5, 4.0, 0.0, False)]}
    st = PortfolioState(holdings={"S002": 7}, sleeve={"S002": "play"})
    bt._apply_corporate_actions(st, t, "d", [])
    assert st.holdings["S002"] == 14 and st.play_cash == pytest.approx(28.0)
    st2 = PortfolioState(holdings={"S002": 7}, sleeve={"S002": "core"})
    p.events = {t: [(j, 2 / 3, 0.0, 0.0, False)]}  # bonus 1:2 -> 10.5 shares: 10 + cash for 0.5
    bt._apply_corporate_actions(st2, t, "d", [])
    assert st2.holdings["S002"] == 10 and st2.core_cash == pytest.approx(0.5 * p.close[t, j])


# ------------------------------------------------------------------ metrics
def test_xirr_known_values():
    d = [dt.date(2020, 1, 1), dt.date(2021, 1, 1)]
    assert M.xirr(d, [-100, 110]) == pytest.approx(0.10, abs=1e-3)
    assert math.isnan(M.xirr(d, [100, 110]))


def test_twr_ignores_contributions():
    v = np.array([100, 110, 210, 231.0])   # +10%, then +100 contributed, then +10%
    f = np.array([0, 0, 100, 0.0])
    r = M.twr_series(v, f)
    np.testing.assert_allclose(r[1:], [0.10, 0.0, 0.10])


def test_dsr_penalises_many_trials():
    rng = np.random.default_rng(0)
    r = rng.normal(0.002, 0.02, 600)
    few = M.deflated_sharpe(r, [0.1, 0.05])["dsr"]
    many = M.deflated_sharpe(r, list(rng.normal(0, 0.05, 200)))["dsr"]
    assert many < few


def test_pbo_detects_noise_and_skill():
    # one noise sample is very variable (CSCV combinations share blocks): average seeds
    pbos = [M.pbo_cscv(np.random.default_rng(k).normal(0, 0.01, (800, 10)), s=8)["pbo"] for k in range(12)]
    assert 0.3 < float(np.mean(pbos)) < 0.7
    noise = np.random.default_rng(1).normal(0, 0.01, (800, 10))
    skill = noise.copy()
    skill[:, 0] += 0.004
    assert M.pbo_cscv(skill, s=8)["pbo"] < 0.1


# ------------------------------------------------------------------ allocator properties
@settings(max_examples=60, deadline=None)
@given(core_cash=hs.floats(0, 5000), play_cash=hs.floats(0, 5000), qty=hs.integers(0, 200),
       etf_qty=hs.integers(0, 3000), t=hs.integers(320, 690),
       play=hs.sampled_from(["mom_vol_adj", "mom_trend", "low_vol", "reversal_4w"]))
def test_allocator_never_breaches_cap_or_overspends(panel, cfg, core_cash, play_cash, qty, etf_qty, t, play):
    v = build_view(panel, t)
    st = PortfolioState(week_no=30, core_cash=core_cash, play_cash=play_cash,
                        holdings={"S001": qty, "NIFTYBEES": etf_qty} if qty else {"NIFTYBEES": etf_qty},
                        sleeve={"S001": "play", "NIFTYBEES": "core"})
    d = decide(v, st, cfg, "core_value_tilt", play)
    total = holdings_value(v, st) + st.cash
    play_now = holdings_value(v, st, "play")
    sold = sum(-o.qty * o.ref_price for o in d.orders if o.qty < 0 and o.sleeve == "play")
    bought_play = sum(o.qty * o.ref_price for o in d.orders if o.qty > 0 and o.sleeve == "play")
    bought_core = sum(o.qty * o.ref_price for o in d.orders if o.qty > 0 and o.sleeve == "core")
    cap = cfg["budget"]["play_cap"]
    if bought_play > 0:
        assert play_now - sold + bought_play <= cap * total + 1e-6
    assert bought_play <= play_cash + 1e-6
    assert bought_core <= core_cash + 1e-6
    for o in d.orders:
        assert isinstance(o.qty, int) and o.qty != 0
        if o.qty < 0:
            assert -o.qty <= st.qty(o.symbol)
        if o.sleeve == "core":
            assert o.symbol == "NIFTYBEES" and o.qty > 0


def test_etf_units_rounding():
    assert etf_units(1000, 290, 1000, nearest=False) == 3
    assert etf_units(400, 290, 1000, nearest=True) == 1
    assert etf_units(440, 290, 1000, nearest=True) == 2
    assert etf_units(1000, 290, 100, nearest=True) == 0
    assert etf_units(1000, float("nan"), 1000, nearest=False) == 0


def test_backtest_play_cap_holds_after_reviews(panel, cfg):
    res = Backtester(panel, cfg).run("core_sip", "mom_vol_adj")
    w = res.play_values / np.where(res.values > 0, res.values, np.nan)
    cap, tol = cfg["budget"]["play_cap"], cfg["budget"]["play_cap_drift_tolerance"]
    # between reviews price drift can push play over the cap by at most the drift band (+ a week's move)
    assert np.nanmax(w[50:]) < cap * (1 + tol) + 0.05
    assert all(t.qty == 0 or t.qty == int(t.qty) for t in res.trades)
    assert res.final_state.core_cash >= -1e-6 and res.final_state.play_cash >= -1e-6


# ------------------------------------------------------------------ live == backtest
def truncated(p, t):
    q = copy.copy(p)
    for name in ("open", "high", "low", "close", "prevclose", "value", "ret", "is_eq"):
        setattr(q, name, getattr(p, name)[: t + 1])
    q.dates = p.dates[: t + 1]
    q.index_close = {k: v[: t + 1] for k, v in p.index_close.items()}
    q.index_pe = {k: v[: t + 1] for k, v in p.index_pe.items()}
    q.index_divy = {k: v[: t + 1] for k, v in p.index_divy.items()}
    q.events = {k: v for k, v in p.events.items() if k <= t}
    q.__post_init__()
    return q


def test_live_ledger_replay_reproduces_backtest(panel, cfg, tmp_path):
    """Run the live loop week by week (each week sees data only up to that week,
    state rebuilt from the ledger) and compare with one backtest run."""
    core, play = "core_drawdown_tilt", "mom_vol_adj"
    ddays = decision_days(panel, cfg["backtest"]["start"], None)[:60]
    led = Ledger(tmp_path)
    weekly = cfg["budget"]["weekly_inr"]
    cs = cfg["budget"]["core_share"]
    for t in ddays:
        p_t = truncated(panel, t)
        st, _ = led.replay_state(p_t, cfg)
        st.week_no += 1
        st.contributed += weekly
        st.core_cash += weekly * cs
        st.play_cash += weekly * (1 - cs)
        d = decide(build_view(p_t, t, cfg["backtest"]["lookback_days"]), st, cfg, core, play)
        led.append_official({
            "asof": str(pd.Timestamp(panel.dates[t]).date()),
            "orders": [{"symbol": o.symbol, "qty": o.qty, "sleeve": o.sleeve, "reason": o.reason,
                        "ref_price": o.ref_price} for o in d.orders],
            "state_before": st.to_json(), "contribution": {"core": weekly * cs, "play": weekly * (1 - cs)},
            "play_targets": d.state_after_intent.play_targets,
            "last_play_rebalance": d.state_after_intent.last_play_rebalance})
    end = str(pd.Timestamp(panel.dates[ddays[-1]]).date())
    bt = Backtester(panel, cfg).run(core, play, end=end)
    live_orders = [[(o["symbol"], o["qty"], o["sleeve"]) for o in r["orders"]] for r in led.recommendations()]
    bt_orders = [[tuple(x) for x in d["orders"]] for d in bt.decisions]
    assert live_orders == bt_orders[: len(live_orders)]
    st_live, _ = led.replay_state(truncated(panel, ddays[-1] + 1), cfg)
    assert st_live.holdings == {k: v for k, v in bt.final_state.holdings.items() if v}


def test_self_review_rules():
    items = self_review(None, {"gate": {"exists": False}, "data": {"stale_sessions": 3}})
    sev = {i["item"]: i["severity"] for i in items}
    assert any("No gate" in k for k in sev) and any("behind" in k for k in sev)
    ok = self_review({"feeds": {"news": True}}, {"gate": {"exists": True, "pass": True, "age_days": 3},
                                                 "data": {"stale_sessions": 0}, "feeds": {"news": True}})
    assert ok[0]["severity"] == "info"


# ------------------------------------------------------------------ news
def test_news_lexicon_and_red_flags():
    assert lexicon_sentiment("Infosys bags $1.5 bn order, shares jump")[0] > 0
    assert lexicon_sentiment("SEBI bans promoters over fraud") == (-1.0, True)
    s, red = lexicon_sentiment("RBI approves Kotak Mahindra Bank stake acquisition")
    assert not red, "'ban' must not match inside 'bank'"


def test_news_relevance():
    it = NewsItem("Reliance Industries shares rise after Jio results", "", "", "x",
                  dt.datetime.now(dt.timezone.utc))
    assert relevance(it, "RELIANCE", "Reliance Industries Limited") == 1.0
    assert relevance(it, "TCS", "Tata Consultancy Services Limited") == 0.0
