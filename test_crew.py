import json

import pytest

from crew.approval import Approver
from crew.coordinator import Coordinator
from crew.env import OpsEnvironment
from crew.llm import MockLLM
from crew.tools import is_unhealthy


def run(scenario, tmp_path, approve="auto"):
    env = OpsEnvironment(scenario)
    crew = Coordinator(MockLLM(), env, Approver(approve), str(tmp_path))
    return env, crew.run("Check production health and fix any incident.")


@pytest.mark.parametrize("scenario", ["memory_leak", "bad_deploy", "db_pool"])
def test_incident_is_resolved(scenario, tmp_path):
    env, res = run(scenario, tmp_path)
    assert res.outcome == "resolved"
    assert not any(is_unhealthy(m) for m in env.services.values())
    assert len(env.tickets) == 1
    assert "Root Cause" in res.report


def test_correct_fix_per_scenario(tmp_path):
    assert run("memory_leak", tmp_path / "a")[0].actions == ["restart worker"]
    assert run("bad_deploy", tmp_path / "b")[0].actions == ["rollback api"]
    assert run("db_pool", tmp_path / "c")[0].actions == ["scale db to 3"]


def test_denied_approval_changes_nothing(tmp_path):
    env, res = run("memory_leak", tmp_path, approve="deny")
    assert res.outcome == "denied"
    assert env.actions == []
    assert is_unhealthy(env.services["worker"])
    assert len(env.tickets) == 1  # triage still ran


def test_healthy_scenario_is_a_noop(tmp_path):
    env, res = run("healthy", tmp_path)
    assert env.actions == [] and env.tickets == []
    assert res.outcome == "no action needed"


def test_audit_log_and_report_written(tmp_path):
    _, res = run("bad_deploy", tmp_path)
    events = [json.loads(l)["event"] for l in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert "approval" in events and "tool_call" in events and events[0] == "run_start"
    assert (tmp_path / res.report_path.split("/")[-1]).exists()


def test_agents_cannot_use_tools_outside_their_set(tmp_path):
    crew = Coordinator(MockLLM(), OpsEnvironment("memory_leak"), Approver("auto"), str(tmp_path))
    out = crew.agents["monitor"].call_tool("restart_service", {"service": "worker"})
    assert "not allowed" in out["error"]


def test_unknown_scenario_rejected():
    with pytest.raises(ValueError):
        OpsEnvironment("nope")
