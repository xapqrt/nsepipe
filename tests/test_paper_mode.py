"""Paper-trading mode: fail-safe default, real fills refused, paper state used, reports labelled."""
from __future__ import annotations

import subprocess
import sys

from nsepipe import config as C
from nsepipe.report.recommend import render_recommendation


def test_default_config_is_paper():
    assert C.trading_mode(C.load()) == "paper"


def test_anything_but_exact_live_fails_safe_to_paper():
    for v in (None, "", "Paper", "LIVE ", "real", "yes", True, 1):
        cfg = {} if v is None else {"trading_mode": v}
        assert C.trading_mode(cfg) == ("live" if str(v).strip().lower() == "live" else "paper")
    assert C.trading_mode({"trading_mode": "live"}) == "live"


def test_real_fill_commands_refused_in_paper_mode():
    for args in (["fill", "NIFTYBEES", "1", "290"], ["import-zerodha", "nonexistent.csv"]):
        r = subprocess.run([sys.executable, "-m", "nsepipe.cli", *args], capture_output=True, text=True)
        assert r.returncode == 2 and "PAPER TRADING" in r.stderr


def _analysis(mode):
    return {"notes": {}, "official": True, "gate": {"exists": True, "pass": True, "age_days": 1}, "core": "core_sip",
            "play": None, "fill_session": "2026-12-07", "asof": "2026-12-04", "week_no": 1,
            "orders": [{"side": "BUY", "symbol": "NIFTYBEES", "qty": 1, "limit_price": 295.0, "est_value": 292.0,
                        "est_charges": 0.4, "sleeve": "core"}],
            "state": {"core_cash": 500.0, "play_cash": 0.0, "contributed": 500.0}, "holdings": [], "total_value": 500.0,
            "market": {}, "data": {"last_day": "2026-12-04", "symbols": 1, "days": 1, "stale_sessions": 0, "gaps": []},
            "feeds": {}, "rec_hash": "x", "config_digest": "y", "trading_mode": mode, "paper_trades": [],
            "scorecard": {}, "fill_audit": {}}


def test_report_is_labelled_paper_and_never_says_buy_on_zerodha():
    md = render_recommendation(_analysis("paper"), C.load())
    assert "PAPER TRADING ONLY" in md and "do NOT place this order" in md and "PAPER BUY" in md
    assert "Zerodha balance" not in md and "nsepipe fill NIFTYBEES" not in md and "you execute on Zerodha" not in md


def test_live_report_unchanged():
    md = render_recommendation(_analysis("live"), C.load())
    assert "PAPER" not in md and "Weekly plan — buy on" in md


def test_paper_state_ignores_real_fills_and_holdings(tmp_path, monkeypatch):
    from nsepipe.ledger.ledger import Ledger, record_fill
    from nsepipe.strategy.portfolio import PortfolioState
    led = Ledger(tmp_path)
    record_fill(led, "2026-12-07", "NIFTYBEES", 50, 290.0)
    (tmp_path / "actual_holdings.yaml").write_text("asof: 2026-12-01\nholdings: {RELIANCE: {qty: 9}}\n")
    paper = PortfolioState()
    paper.holdings = {"NIFTYBEES": 1}
    monkeypatch.setattr(Ledger, "replay_state", lambda self, panel, cfg: (paper, {}))
    st, info = led.current_state(panel=None, cfg={"trading_mode": "paper"})
    assert st.holdings == {"NIFTYBEES": 1} and info["mode"] == "paper" and "PAPER" in info["source"]
