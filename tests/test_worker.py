"""Always-on worker: scheduling windows, lock courtesy, failure isolation, inbox ordering,
and the news-relevance rules it relies on. No network."""
from __future__ import annotations

import datetime as dt
import fcntl
import json

import pytest

from nsepipe import config as C
from nsepipe import worker as W
from nsepipe.news.feeds import NewsItem
from nsepipe.news.score import relevance


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    c = C.load(overrides={"paths": {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports"),
                                    "ledger_dir": str(tmp_path / "ledger")}})
    for k in ("data_dir", "reports_dir", "ledger_dir"):
        c.path(k).mkdir(parents=True, exist_ok=True)
    return c


def at(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=W.IST)


def test_windows_and_due():
    j = W.Job("x", lambda c: {}, 20, W.weekdays("17:30", "23:59"))
    fri_eve, sat_eve, fri_noon = at(2026, 12, 4, 18, 0), at(2026, 12, 5, 18, 0), at(2026, 12, 4, 12, 0)
    assert W.is_due(j, None, fri_eve)
    assert not W.is_due(j, None, sat_eve)       # weekend
    assert not W.is_due(j, None, fri_noon)      # outside window
    assert not W.is_due(j, (fri_eve - dt.timedelta(minutes=5)).isoformat(), fri_eve)
    assert W.is_due(j, (fri_eve - dt.timedelta(minutes=25)).isoformat(), fri_eve)


def test_job_table_is_sane():
    names = [j.name for j in W.JOBS]
    assert len(names) == len(set(names))
    assert {"eod_watch", "announcements", "disclosures", "paper_settle", "panel_cache", "integrity", "inbox"} <= set(names)
    # jobs that rewrite shared data must respect the pipeline lock
    assert all(j.needs_lock for j in W.JOBS if j.name in ("eod_watch", "panel_cache"))


def test_lock_held_by_scheduled_run_skips_job(cfg):
    calls = []
    job = W.Job("locked", lambda c: calls.append(1) or {"status": "ran"}, 1, W.always, needs_lock=True)
    lock = cfg.path("data_dir") / ".nsepipe.lock"
    with open(lock, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        st = W.run_job(cfg, job, {"jobs": {}})
    assert not calls and st["last_status"].startswith("skipped")
    st = W.run_job(cfg, job, {"jobs": {}})
    assert calls == [1] and st["last_status"] == "ran"


def test_failing_job_is_isolated_and_counted(cfg):
    def boom(_c):
        raise RuntimeError("feed down")
    job = W.Job("boom", boom, 1, W.always)
    state = {"jobs": {}}
    for _ in range(3):
        W.run_job(cfg, job, state)
    js = state["jobs"]["boom"]
    assert js["consecutive_errors"] == 3 and "feed down" in js["last_status"]
    W.run_job(cfg, W.Job("boom", lambda c: {"status": "ok"}, 1, W.always), state)
    assert state["jobs"]["boom"]["consecutive_errors"] == 0


def test_run_forever_writes_heartbeat_and_state(cfg, monkeypatch):
    monkeypatch.setattr(W, "JOBS", [W.Job("noop", lambda c: {"status": "ok"}, 1, W.always)])
    W.run_forever(cfg, tick_s=0, max_loops=1)
    assert W.heartbeat_age_min(cfg) is not None and W.heartbeat_age_min(cfg) < 1
    st = json.loads((cfg.path("data_dir") / "worker_state.json").read_text())
    assert st["jobs"]["noop"]["last_status"] == "ok"


def test_inbox_orders_critical_and_holdings_first(cfg):
    an = cfg.path("reports_dir") / "latest"
    an.mkdir(parents=True)
    (an / "analysis.json").write_text(json.dumps({"holdings": [{"symbol": "AAA"}], "watchlist": [{"symbol": "BBB"}]}))
    news = cfg.path("data_dir") / "inbox" / "news"
    news.mkdir(parents=True)
    rows = [
        {"key": "1", "symbol": "BBB", "held": False, "title": "BBB wins order", "source": "s", "published": "2026-12-06T10:00",
         "relevance": 1, "sentiment": 0.8, "red_flag": False, "link": "l1"},
        {"key": "2", "symbol": "AAA", "held": True, "title": "AAA auditor resigns", "source": "s", "published": "2026-12-06T09:00",
         "relevance": 1, "sentiment": -1.0, "red_flag": True, "link": "l2"},
        {"key": "3", "symbol": "AAA", "held": True, "title": "AAA AGM notice", "source": "s", "published": "2026-12-06T11:00",
         "relevance": 1, "sentiment": 0.0, "red_flag": False, "link": "l3"},
    ]
    (news / "2026-12-06.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    res = W.job_inbox(cfg)
    d = json.loads((cfg.path("reports_dir") / "agent_inbox" / "latest.json").read_text())
    assert res["critical"] == 1 and "AAA" in d["critical"][0]["what"]
    assert [h["key"] for h in d["holdings"]] == ["2", "3"]          # red flag before neutral
    assert [n["key"] for n in d["top_universe_news"]] == ["1"]
    md = (cfg.path("reports_dir") / "agent_inbox" / "latest.md").read_text()
    assert "auditor resigns" in md and "nothing here changes an order" in md


def _n(title, query=""):
    return NewsItem(title, "", "", "x", dt.datetime.now(dt.timezone.utc), query)


@pytest.mark.parametrize("title,sym,name,want", [
    ("Raideep Industries share price live NSE/BSE - CNBC", "BSE", "BSE Limited", False),
    ("BSE shares gain 3% as exchange gets SEBI nod", "BSE", "BSE Limited", True),
    ("Oracle's five-year CDS widens", "OFSS", "Oracle Financial Services Software Limited", False),
    ("Tech Mahindra declares dividend", "M&M", "Mahindra & Mahindra Limited", False),
    ("Mahindra & Mahindra declares Rs 33 dividend", "M&M", "Mahindra & Mahindra Limited", True),
    ("HDFC Bank shares gain", "HDFCBANK", "HDFC Bank Limited", True),
])
def test_relevance_rejects_namesakes(title, sym, name, want):
    assert (relevance(_n(title), sym, name) >= 0.6) is want
