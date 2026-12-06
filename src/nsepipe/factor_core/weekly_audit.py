"""Weekly Automated Shadow-vs-Live Drift Audit (#20).

Produces a crisp 10-line executive summary for Sunday review:
  * Air-gap & circuit breaker status
  * 1-week & cumulative paper P&L and alpha vs Nifty 50
  * Optional AMFI NAVAll.txt cross-check
  * CPCV robustness summary
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from ..execution_ops import coin_nav_cutoff_status, resolve_capital_tier
from ..merkle import compute_ledger_merkle_root
from ..security import assert_read_only_environment, check_circuit_breakers
from .amfi import crosscheck_navs_with_amfi, fetch_amfi_navall
from .cpcv import run_factor_cpcv
from .mf_feed import FactorPanel, load_factor_panel
from .paper import paper_status


def run_weekly_audit(
    cfg: dict,
    panel: FactorPanel | None = None,
    refresh: bool = True,
    check_amfi: bool = True,
    today: dt.date | None = None,
) -> dict[str, Any]:
    assert_read_only_environment()
    data_dir = cfg.path("data_dir")
    panel = panel or load_factor_panel(cfg, data_dir, refresh=refresh)
    today = today or dt.date.today()

    cb = check_circuit_breakers(panel.dates, panel.navs, panel.keys, today=today)
    st = paper_status(cfg, panel=panel, refresh=False)

    amfi_res: dict[str, Any] = {"skipped": True}
    if check_amfi:
        try:
            amfi_tbl = fetch_amfi_navall()
            mfapi_latest = {
                int(panel.specs[k].mf_code): float(panel.navs[-1, j])
                for j, k in enumerate(panel.keys)
                if panel.specs[k].mf_code is not None
            }
            amfi_res = crosscheck_navs_with_amfi(mfapi_latest, amfi_tbl)
        except Exception as e:
            amfi_res = {"ok": False, "error": str(e)}

    cpcv_res = run_factor_cpcv(panel, cfg) if panel.n_days >= 200 else {"skipped": "insufficient history"}

    merkle = compute_ledger_merkle_root(cfg.path("ledger_dir"))
    tier = resolve_capital_tier(st["factor_core"]["value_inr"])
    cutoff = coin_nav_cutoff_status()
    out = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "asof": st["asof"],
        "circuit_breaker": {"ok": cb.ok, "alerts": cb.alerts},
        "amfi_crosscheck": amfi_res,
        "paper_status": st,
        "cpcv": cpcv_res,
        "capital_tier": tier,
        "coin_cutoff": cutoff,
        "merkle": merkle,
    }

    rdir = Path(cfg.path("reports_dir")) / "paper"
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / "weekly_audit.json").write_text(json.dumps(out, indent=2, default=str))
    (rdir / "weekly_audit.md").write_text(_render_audit_md(out))
    return out


def _render_audit_md(out: dict) -> str:
    cb = out["circuit_breaker"]
    st = out["paper_status"]
    fc = st["factor_core"]
    bm = st["shadow_nifty50"]
    cpcv = out["cpcv"]
    amfi = out["amfi_crosscheck"]

    lines = [
        f"# Weekly Executive Audit ({out['asof']})",
        "",
        f"- **Air-gap & Circuit Breakers:** {'PASS' if cb['ok'] else 'HALTED — ' + '; '.join(cb['alerts'])}",
        f"- **Paper Portfolio:** ₹{fc['value_inr']:.2f} on ₹{fc['invested_inr']:.2f} invested ({fc['return_pct']:+.2f}%)",
        f"- **Shadow Nifty 50 SIP:** ₹{bm['value_inr']:.2f} on ₹{bm['invested_inr']:.2f} invested ({bm['return_pct']:+.2f}%)",
        f"- **Alpha vs Nifty 50:** **₹{st['alpha_vs_nifty50_inr']:+.2f} ({st['alpha_vs_nifty50_bps']:+.1f} bps)**",
        f"- **AMFI NAVAll.txt Cross-Check:** {'PASS' if amfi.get('ok') else amfi.get('error', 'skipped/warn')}",
        f"- **CPCV Robustness:** median OOS Sharpe `{cpcv.get('median_oos_sharpe')}`, "
        f"`{cpcv.get('pct_paths_beating_nifty')}%` of purged paths beat Nifty 50",
        f"- **Capital Tier:** {out['capital_tier']['label']} — {out['capital_tier']['active_vehicle']}",
        f"- **Zerodha Coin Cut-off:** {out['coin_cutoff']['message']}",
        f"- **Ledger SHA-256 Merkle Root:** `{out['merkle']['merkle_root'][:16]}...` ({out['merkle']['n_files']} files)",
    ]
    return "\n".join(lines) + "\n"
