"""Hypothesis pre-registration.

Every candidate the gate may evaluate must first be written to the append-only,
hash-chained registry `research/hypotheses/registry.jsonl` with: what it claims,
why (evidence), its exact parameters, which parameters get the +/-20% flatness
wiggle, and a timestamp. Rules enforced by `verify()` (and therefore by the gate):

  1. The chain is intact: each entry's hash covers its content and the previous
     hash, so editing or deleting history is detected.
  2. An id is immutable: different parameters need a new id (no silent re-tuning).
  3. Registered BEFORE first test: the first trial of an id in ledger/trials.jsonl
     must be later than its registration (except entries flagged `retro`, the
     original seven candidates, which were fixed in config before the first gate
     run on 2026-12-06 and are disclosed as such in every report).
  4. Only registered ids can be activated in config.yaml.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from .config import ROOT

REGISTRY = ROOT / "research" / "hypotheses" / "registry.jsonl"
FAMILIES = {"core", "play", "chooser", "paper"}  # paper = forward-only experiments outside the stock gate
PAPER_CLASSES = {"factor_core_dynamic", "factor_core_static"}
REQUIRED = {"id", "family", "class", "params", "wiggle", "hypothesis", "rationale"}

# Timestamps. From v1.1 every writer stamps with an explicit UTC offset. Legacy
# naive stamps keep their writer's zone: registry entries were stamped in IST
# (Asia/Kolkata), trial first_seen stamps in UTC (the VM clock).
_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
_UTC = dt.timezone.utc


def _aware(s: str, naive_zone: dt.timezone) -> dt.datetime:
    d = dt.datetime.fromisoformat(s)
    return d if d.tzinfo is not None else d.replace(tzinfo=naive_zone)



class RegistryError(RuntimeError):
    pass


def _hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def load(path: Path = REGISTRY) -> list[dict]:
    if not Path(path).exists():
        return []
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def by_id(path: Path = REGISTRY) -> dict[str, dict]:
    return {e["id"]: e for e in load(path)}


def _validate_class(entry: dict) -> None:
    fam, cls, params = entry["family"], entry["class"], entry["params"]
    if fam == "chooser":
        return
    if fam == "paper":
        if cls not in PAPER_CLASSES:
            raise RegistryError(f"unknown paper class {cls!r}; known: {sorted(PAPER_CLASSES)}")
        return
    from .strategy.core import CORE_STRATEGIES
    from .strategy.play import PLAY_STRATEGIES
    reg = CORE_STRATEGIES if fam == "core" else PLAY_STRATEGIES
    if cls not in reg:
        raise RegistryError(f"unknown {fam} class {cls!r}; known: {sorted(reg)}")
    try:
        reg[cls](**params)
    except TypeError as e:
        raise RegistryError(f"params do not fit {cls}: {e}") from e
    for w in entry["wiggle"]:
        v = params.get(w)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise RegistryError(f"wiggle parameter {w!r} must be numeric in params")


def register(entry: dict, path: Path = REGISTRY, now: str | None = None) -> dict:
    missing = REQUIRED - set(entry)
    if missing:
        raise RegistryError(f"missing fields: {sorted(missing)}")
    if entry["family"] not in FAMILIES:
        raise RegistryError(f"family must be one of {FAMILIES}")
    _validate_class(entry)
    entries = load(path)
    for e in entries:
        if e["id"] == entry["id"]:
            same = (e["params"] == entry["params"] and e["class"] == entry["class"])
            if same:
                return e  # idempotent re-registration
            raise RegistryError(f"id {entry['id']!r} already registered with different parameters; "
                                f"register a NEW id (ids are immutable)")
    rec = {k: entry[k] for k in sorted(entry)}
    rec.setdefault("retro", False)
    rec.setdefault("evidence", "")
    rec["registered_at"] = now or dt.datetime.now(_IST).isoformat(timespec="seconds")
    rec["prev"] = entries[-1]["hash"] if entries else "genesis"
    rec["hash"] = _hash(rec)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def register_file(yaml_path: Path, path: Path = REGISTRY, enforce_rate_limit: bool = True) -> list[dict]:
    docs = yaml.safe_load(Path(yaml_path).read_text())
    docs = docs if isinstance(docs, list) else [docs]
    if enforce_rate_limit:
        non_retro = [d for d in docs if not d.get("retro")]
        if non_retro:
            from .security import check_registration_rate_limit
            ok, probs = check_registration_rate_limit(load(path), non_retro)
            if not ok:
                raise RegistryError("; ".join(probs))
    return [register(d, path) for d in docs]


def verify(path: Path = REGISTRY, trials: list[dict] | None = None, active: list[str] | None = None) -> dict:
    entries = load(path)
    problems: list[str] = []
    prev = "genesis"
    ids = {}
    for i, e in enumerate(entries):
        if e.get("prev") != prev:
            problems.append(f"chain broken at line {i + 1} ({e.get('id')})")
        if _hash(e) != e.get("hash"):
            problems.append(f"entry {e.get('id')} was edited after registration (hash mismatch)")
        if e["id"] in ids:
            problems.append(f"duplicate id {e['id']}")
        ids[e["id"]] = e
        prev = e.get("hash")
    first_trial: dict[str, str] = {}
    for t in trials or []:
        hid = t.get("config", {}).get("hypothesis")
        if hid and (hid not in first_trial or t["first_seen"] < first_trial[hid]):
            first_trial[hid] = t["first_seen"]
    late = []
    for hid, ts in first_trial.items():
        e = ids.get(hid)
        if e is None:
            problems.append(f"trial of unregistered hypothesis {hid}")
        elif not e.get("retro") and _aware(ts, _UTC) < _aware(e["registered_at"], _IST):
            late.append(hid)
            problems.append(f"{hid} was tested ({ts}) before it was registered ({e['registered_at']})")
    for a in active or []:
        if a not in ids:
            problems.append(f"active candidate {a!r} is not pre-registered")
    return {"ok": not problems, "problems": problems, "n_entries": len(entries),
            "retro": [e["id"] for e in entries if e.get("retro")], "head": prev}


def candidate_params(entry: dict) -> dict:
    p = dict(entry["params"])
    p["class"] = entry["class"]
    return p


# Parameters that are counts must stay integers; everything else is wiggled continuously.
INTEGER_PARAMS = {"top_k", "rebalance_weeks", "max_weeks", "hold_weeks"}


def neighbours(entry: dict, frac: float = 0.20) -> list[tuple[str, dict]]:
    """+/-frac wiggles of each wiggle parameter, one at a time. Count parameters
    (INTEGER_PARAMS) are rounded and moved by at least 1; others are scaled exactly."""
    out = []
    base = entry["params"]
    for w in entry["wiggle"]:
        v = base[w]
        for sgn in (-1, 1):
            nv = v * (1 + sgn * frac)
            if w in INTEGER_PARAMS:
                nv = int(round(nv))
                if nv == v:
                    nv = v + sgn
                nv = max(1, nv)
            else:
                nv = round(float(nv), 6)
            if nv == v:
                continue
            p = dict(base)
            p[w] = nv
            out.append((f"{entry['id']}~{w}={nv}", p))
    return out


def summary_table(entries: list[dict]) -> list[dict[str, Any]]:
    return [{"id": e["id"], "family": e["family"], "class": e["class"], "registered_at": e["registered_at"],
             "retro": e.get("retro", False), "hypothesis": e["hypothesis"]} for e in entries]


def strategy_cfg(cfg: dict, with_neighbours: bool = False, path: Path = REGISTRY) -> dict:
    """Return cfg with strategies.core_candidates / play_candidates filled from the
    registry for every active id (and optionally every +/-20% neighbour)."""
    from .config import Config, deep_merge
    reg = by_id(path)
    st = cfg.get("strategies", {})
    act_core = list(st.get("active_core", st.get("core_candidates", {}).keys()))
    act_play = list(st.get("active_play", st.get("play_candidates", {}).keys()))
    core_c, play_c = {}, {}
    for fam, ids, dest in (("core", act_core, core_c), ("play", act_play, play_c)):
        for i in ids:
            if i in reg:
                e = reg[i]
                dest[i] = candidate_params(e)
                if with_neighbours:
                    for nid, p in neighbours(e, float(reg.get(st.get("chooser", "chooser_v1"), {})
                                                       .get("params", {}).get("flat_frac", 0.20))):
                        dest[nid] = {**p, "class": e["class"]}
            elif i in st.get("core_candidates", {}) or i in st.get("play_candidates", {}):
                dest[i] = (st.get("core_candidates", {}) | st.get("play_candidates", {}))[i]
    out = deep_merge(dict(cfg), {"strategies": {"core_candidates": core_c, "play_candidates": play_c,
                                                "active_core": act_core, "active_play": act_play}})
    return Config(out)
