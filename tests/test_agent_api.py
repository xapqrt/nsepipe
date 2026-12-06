"""Tests for the Agent-First JSON Interface (`nsepipe agent {brief,doctor,schema}`)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from nsepipe import config as C
from nsepipe.agent_api import agent_brief, agent_doctor, agent_schema


def test_agent_brief_doctor_and_schema(tmp_path):
    cfg = C.Config(C.deep_merge(C.load(), {
        "paths": {
            "data_dir": str(tmp_path / "data"),
            "reports_dir": str(tmp_path / "reports"),
            "ledger_dir": str(tmp_path / "ledger"),
        }
    }))

    brief = agent_brief(cfg)
    assert brief["air_gap_ok"] is True
    assert brief["status"] == "NEEDS_ACTION"
    assert any(a["cmd"] == "nsepipe paper plan" for a in brief["next_actions"])
    assert len(brief["merkle"]["root"]) == 64

    doc = agent_doctor(cfg)
    assert doc["overall_ok"] is True
    assert doc["checks"]["air_gap"]["ok"] is True
    assert doc["checks"]["factor_core_config"]["ok"] is True
    assert doc["checks"]["gitignore_safe"]["ok"] is True

    sch = agent_schema()
    assert sch["read_only_broker"] is True
    names = {t["name"] for t in sch["tools"]}
    assert {"nsepipe_agent_brief", "nsepipe_paper_plan", "nsepipe_paper_buy", "nsepipe_weekly_audit"} <= names


def test_agent_cli_outputs_valid_json():
    out = subprocess.check_output(
        [sys.executable, "-m", "nsepipe.cli", "agent", "schema"],
        env={**dict(__import__("os").environ), "PYTHONPATH": str(C.ROOT / "src")},
        text=True,
    )
    parsed = json.loads(out)
    assert parsed["name"] == "nsepipe"
    assert len(parsed["tools"]) >= 8
