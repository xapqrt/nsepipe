"""SHA-256 Merkle-root ledger integrity verifier & Sunday webhook digest (#39)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import requests


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def merkle_root(leaves: list[str]) -> str:
    """Compute a deterministic SHA-256 Merkle root over ordered hex leaf digests."""
    if not leaves:
        return sha256_hex(b"EMPTY_LEDGER")
    layer = [sha256_hex(x.encode()) for x in leaves]
    while len(layer) > 1:
        if len(layer) % 2 == 1:
            layer.append(layer[-1])
        layer = [sha256_hex((layer[i] + layer[i + 1]).encode()) for i in range(0, len(layer), 2)]
    return layer[0]


def compute_ledger_merkle_root(ledger_dir: str | Path, registry_path: str | Path | None = None) -> dict[str, Any]:
    """Hash every JSONL ledger file + hypothesis registry into a single verifiable Merkle root."""
    ld = Path(ledger_dir)
    files = sorted(ld.glob("*.jsonl")) if ld.exists() else []
    if registry_path and Path(registry_path).exists():
        files.append(Path(registry_path))

    file_hashes = {}
    leaves = []
    for f in files:
        h = sha256_hex(f.read_bytes())
        file_hashes[f.name] = h
        leaves.append(f"{f.name}:{h}")

    return {
        "merkle_root": merkle_root(leaves),
        "n_files": len(files),
        "files": file_hashes,
    }


def format_sunday_digest(audit: dict[str, Any], merkle: dict[str, Any]) -> str:
    """Compact 8-line Telegram/Discord-ready weekly digest."""
    st = audit["paper_status"]
    fc = st["factor_core"]
    cb_ok = audit["circuit_breaker"]["ok"]
    return (
        f"nsepipe Weekly Audit ({audit['asof']})\n"
        f"Status: {'OK' if cb_ok else 'HALTED'}\n"
        f"Factor Core+: Rs {fc['value_inr']:.2f} ({fc['return_pct']:+.2f}%)\n"
        f"Alpha vs Nifty 50: Rs {st['alpha_vs_nifty50_inr']:+.2f} ({st['alpha_vs_nifty50_bps']:+.1f} bps)\n"
        f"Ledger Merkle Root: {merkle['merkle_root'][:16]}... ({merkle['n_files']} files)"
    )


def send_webhook_digest(webhook_url: str, message: str, timeout: int = 10) -> bool:
    """Optional read-only notification push (Discord/Telegram-compatible JSON payload)."""
    r = requests.post(webhook_url, json={"content": message, "text": message}, timeout=timeout)
    return 200 <= r.status_code < 300
