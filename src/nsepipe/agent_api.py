"""Unified Agent-First JSON Interface for Fo (`nsepipe agent {brief,schema,doctor}`).

Designed so an autonomous AI agent can inspect complete system state, health,
exact tool schemas, and prioritized next actions in a single deterministic JSON call.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from . import config as C
from . import registry as R
from .execution_ops import coin_nav_cutoff_status, resolve_capital_tier
from .merkle import compute_ledger_merkle_root
from .security import assert_read_only_environment


def _read_json_if_exists(p: Path) -> dict | None:
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def agent_brief(cfg: C.Config) -> dict[str, Any]:
    """Single-call JSON state briefing + prioritized `next_actions` for Fo."""
    assert_read_only_environment()
    rdir = Path(cfg.path("reports_dir")) / "paper"
    ldir = Path(cfg.path("ledger_dir"))

    plan = _read_json_if_exists(rdir / "paper_plan.json")
    scorecard = _read_json_if_exists(rdir / "paper_scorecard.json")
    audit = _read_json_if_exists(rdir / "weekly_audit.json")
    merkle = compute_ledger_merkle_root(ldir, R.REGISTRY)
    cutoff = coin_nav_cutoff_status()

    port_val = float(scorecard["factor_core"]["value_inr"]) if scorecard else 0.0
    tier = resolve_capital_tier(port_val)

    actions: list[dict[str, str]] = []
    status = "OK"

    if plan and not plan.get("circuit_breaker", {}).get("ok", True):
        status = "HALTED"
        actions.append({
            "priority": "CRITICAL",
            "cmd": "nsepipe agent doctor",
            "reason": "Circuit breaker halted buys: " + "; ".join(plan["circuit_breaker"].get("alerts", [])),
        })
    elif plan is None:
        status = "NEEDS_ACTION"
        actions.append({
            "priority": "HIGH",
            "cmd": "nsepipe paper plan",
            "reason": "No dry paper plan generated yet for this week.",
        })
    elif not scorecard or scorecard.get("n_paper_buys", 0) == 0:
        status = "NEEDS_ACTION"
        actions.append({
            "priority": "HIGH",
            "cmd": 'nsepipe paper buy --note "week-1 dry run"',
            "reason": "Paper plan is ready; log the dry paper buy to start the 1-week benchmark clock.",
        })
    else:
        actions.append({
            "priority": "NORMAL",
            "cmd": "nsepipe paper status",
            "reason": "Refresh live NAVs and check alpha (bps) vs Shadow Nifty 50 SIP.",
        })

    if audit is None:
        actions.append({
            "priority": "MEDIUM",
            "cmd": "nsepipe weekly-audit",
            "reason": "Run Sunday executive audit (AMFI cross-check, CPCV, Merkle root).",
        })

    return {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "status": status,
        "trading_mode": C.trading_mode(cfg),
        "real_money": "OFF - paper trading only; never tell the human to buy" if C.is_paper(cfg)
                      else "ON - human executes the gate-enacted plan in reports/latest/recommendation.md",
        "air_gap_ok": True,
        "weekly_budget_inr": float(cfg["factor_core"]["weekly_inr"]),
        "capital_tier": tier,
        "coin_cutoff": cutoff,
        "merkle": {"root": merkle["merkle_root"], "n_files": merkle["n_files"]},
        "latest_plan": {
            "asof": plan["asof"],
            "regime": plan["regime"],
            "orders": plan["orders"],
        } if plan else None,
        "latest_scorecard": {
            "asof": scorecard["asof"],
            "n_paper_buys": scorecard["n_paper_buys"],
            "factor_value_inr": scorecard["factor_core"]["value_inr"],
            "alpha_vs_nifty50_bps": scorecard["alpha_vs_nifty50_bps"],
        } if scorecard else None,
        "next_actions": actions,
    }


def agent_doctor(cfg: C.Config) -> dict[str, Any]:
    """Full environment, security, config, and hash-chain diagnostics for Fo."""
    checks: dict[str, Any] = {}

    try:
        assert_read_only_environment()
        checks["air_gap"] = {"ok": True}
    except PermissionError as e:
        checks["air_gap"] = {"ok": False, "error": str(e)}

    funds = cfg["factor_core"]["funds"]
    w_sum = sum(float(f["base_weight"]) for f in funds.values())
    checks["factor_core_config"] = {
        "ok": abs(w_sum - 1.0) < 1e-9,
        "n_funds": len(funds),
        "base_weight_sum": round(w_sum, 4),
    }

    reg_v = R.verify()
    checks["registry_chain"] = {"ok": reg_v["ok"], "n_entries": reg_v["n_entries"], "problems": reg_v["problems"]}

    gi = C.ROOT / ".gitignore"
    gi_lines = [l.strip() for l in gi.read_text().splitlines()] if gi.exists() else []
    checks["gitignore_safe"] = {
        "ok": ("/data/" in gi_lines and "data/" not in gi_lines and "actual_holdings.yaml" in gi_lines),
    }

    data_pkg = C.ROOT / "src" / "nsepipe" / "data"
    checks["nse_data_module_present"] = {
        "ok": data_pkg.exists(),
        "note": "present" if data_pkg.exists() else "missing (extract zip over local repo to keep src/nsepipe/data/)",
    }

    merkle = compute_ledger_merkle_root(cfg.path("ledger_dir"), R.REGISTRY)
    checks["merkle_root"] = merkle["merkle_root"]

    overall_ok = all(
        v.get("ok", True) for k, v in checks.items()
        if isinstance(v, dict) and k != "nse_data_module_present"
    )
    return {
        "python": sys.version.split()[0],
        "overall_ok": overall_ok,
        "checks": checks,
    }


def agent_schema() -> dict[str, Any]:
    """Tool-calling JSON schemas (OpenAI/Gemini/MCP compatible) for Fo."""
    return {
        "name": "nsepipe",
        "version": "3.0.0",
        "read_only_broker": True,
        "tools": [
            {
                "name": "nsepipe_agent_brief",
                "command": "nsepipe agent brief",
                "description": "Get complete portfolio status, Coin NAV cut-off, Capital Tier, Merkle root, and prioritized next_actions in one JSON call.",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_agent_doctor",
                "command": "nsepipe agent doctor",
                "description": "Run security air-gap, config weight bounds, registry hash-chain, and environment diagnostics.",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_paper_plan",
                "command": "nsepipe paper plan",
                "description": "Generate this week's Rs 500 Dynamic Factor Core+ buy plan (HRP x Momentum + 200-DMA regime) with circuit breakers.",
                "parameters": {
                    "type": "object",
                    "properties": {"cached": {"type": "boolean", "description": "Use cached NAV parquets without network calls"}},
                },
            },
            {
                "name": "nsepipe_paper_buy",
                "command": "nsepipe paper buy",
                "description": "Log a DRY PAPER BUY into ledger/paper_portfolio.jsonl alongside a matched Shadow Nifty 50 SIP fill.",
                "parameters": {
                    "type": "object",
                    "properties": {"note": {"type": "string", "description": "Audit note for this paper buy"}},
                },
            },
            {
                "name": "nsepipe_paper_status",
                "command": "nsepipe paper status",
                "description": "Mark dry paper portfolio and Shadow Nifty 50 SIP to latest NAVs and report Rs P&L and alpha (bps).",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_weekly_audit",
                "command": "nsepipe weekly-audit",
                "description": "Run Sunday executive audit: circuit breakers, AMFI NAVAll.txt cross-check, 15-path CPCV, and ledger Merkle root.",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_paper_backtest",
                "command": "nsepipe paper backtest",
                "description": "Run causal walk-forward backtest of Dynamic Factor Core+ vs Static Blend vs Nifty 50 Direct SIP.",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_paper_cpcv",
                "command": "nsepipe paper cpcv",
                "description": "Run Combinatorial Purged Cross-Validation (CPCV) with embargo across regime splits.",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_paper_stress",
                "command": "nsepipe paper stress",
                "description": "Run circular block-bootstrap Monte Carlo XIRR stress test on weekly Rs 500 cash flows.",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "nsepipe_import_zerodha",
                "command": "nsepipe import-zerodha <csv_file>",
                "description": "Import Zerodha Console equity tradebook CSV into ledger/fills.jsonl with trade_id deduplication.",
                "parameters": {
                    "type": "object",
                    "properties": {"csv_file": {"type": "string"}},
                    "required": ["csv_file"],
                },
            },
        ],
    }
