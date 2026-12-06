"""Zerodha Console Equity Tradebook & Coin MF Orderbook CSV Importer (#18).

Eliminates manual `nsepipe fill` typos by importing official Zerodha CSV exports
with automatic deduplication on trade_id / order_id.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd


def _jl_read(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def _jl_append(p: Path, rec: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as fh:
        fh.write(json.dumps(rec, sort_keys=True, default=str) + "\n")


def import_zerodha_tradebook(csv_path: str | Path, ledger_dir: str | Path) -> dict[str, Any]:
    """Import a Zerodha Console equity tradebook CSV into `<ledger_dir>/fills.jsonl`."""
    df = pd.read_csv(csv_path)
    cols = {c.strip().lower(): c for c in df.columns}
    required = ("symbol", "trade_date", "trade_type", "quantity", "price")
    for r in required:
        if r not in cols:
            raise ValueError(f"Missing column {r!r} in Zerodha tradebook CSV (found {list(df.columns)})")

    fills_p = Path(ledger_dir) / "fills.jsonl"
    existing = _jl_read(fills_p)
    seen_ids = {str(r.get("trade_id")) for r in existing if r.get("trade_id")}

    added = skipped = 0
    tid_col = cols.get("trade_id") or cols.get("order_id")
    isin_col = cols.get("isin")

    for _, row in df.iterrows():
        tid = str(row[tid_col]).strip() if tid_col and pd.notna(row[tid_col]) else None
        if tid and tid in seen_ids:
            skipped += 1
            continue
        side = str(row[cols["trade_type"]]).strip().upper()
        if side not in ("BUY", "SELL"):
            skipped += 1
            continue
        rec = {
            "date": str(pd.Timestamp(row[cols["trade_date"]]).date()),
            "symbol": str(row[cols["symbol"]]).strip().upper(),
            "isin": str(row[isin_col]).strip().upper() if isin_col and pd.notna(row[isin_col]) else "",
            "side": side,
            "qty": int(round(float(row[cols["quantity"]]))),
            "price": float(row[cols["price"]]),
            "trade_id": tid,
            "source": "zerodha_tradebook_csv",
        }
        _jl_append(fills_p, rec)
        if tid:
            seen_ids.add(tid)
        added += 1

    return {"added": added, "skipped": skipped, "ledger": str(fills_p)}
