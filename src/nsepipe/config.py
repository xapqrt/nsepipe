"""Config loading. The YAML file is the single source of truth for behaviour."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "config.yaml"


class Config(dict):
    """dict with attribute access and resolved paths."""

    def __getattr__(self, k: str) -> Any:
        try:
            v = self[k]
        except KeyError as e:
            raise AttributeError(k) from e
        return Config(v) if isinstance(v, dict) and not isinstance(v, Config) else v

    def path(self, key: str) -> Path:
        p = Path(self["paths"][key])
        return p if p.is_absolute() else (ROOT / p)

    def digest(self) -> str:
        """Stable hash of the config, logged with every run for reproducibility."""
        return hashlib.sha256(json.dumps(self, sort_keys=True, default=str).encode()).hexdigest()[:12]


def trading_mode(cfg: dict) -> str:
    """'live' only if config says exactly 'live'; anything else (missing, typo) fails safe to 'paper'."""
    return "live" if str(cfg.get("trading_mode", "paper")).strip().lower() == "live" else "paper"


def is_paper(cfg: dict) -> bool:
    return trading_mode(cfg) == "paper"


def _dates(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _dates(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_dates(v) for v in obj]
    if isinstance(obj, dt.date):
        return obj
    return obj


def load(path: str | os.PathLike | None = None, overrides: dict | None = None) -> Config:
    p = Path(path or os.environ.get("NSEPIPE_CONFIG", DEFAULT_CONFIG))
    with open(p) as f:
        raw = yaml.safe_load(f)
    cfg = Config(_dates(raw))
    if overrides:
        cfg = Config(deep_merge(cfg, overrides))
    return cfg


def deep_merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(dict(a))
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def to_date(x: Any) -> dt.date | None:
    if x is None:
        return None
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    return dt.date.fromisoformat(str(x))
