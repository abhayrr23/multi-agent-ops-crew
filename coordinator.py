"""The coordinator: plans the work, routes steps to agents, and assembles the report."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .agents import AGENT_CLASSES
from .approval import Approver
from .env import OpsEnvironment
from .memory import SharedMemory
from .tools import build_tools

DEFAULT_PIPELINE = ["monitor", "log_analyst", "triage", "remediation", "reporter"]


@dataclass
class RunResult:
    plan: list = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    report: str = ""
    report_path: str = ""
    outcome: str = ""


class Coordinator:
    def __init__(self, llm, env: OpsEnvironment, approver: Approver, out_dir: str = "output", on_event=None):
        self.llm = llm
        self.env = env
        self.out_dir = Path(out_dir)
        self.on_event = on_event or (lambda *a, **k: None)
        self.memory = SharedMemory(self.out_dir / "audit.jsonl")
        tools = build_tools(env)
        self.agents = {cls.name: cls(llm, tools, self.memory, approver) for cls in AGENT_CLASSES}

    # ---- planning --------------------------------------------------------
    def make_plan(self, request: str) -> list:
        if self.llm.is_mock:
            return [{"agent": a, "task": request} for a in DEFAULT_PIPELINE]
        catalog = "\n".join(f"- {n}: {a.role}" for n, a in self.agents.items())
        system = (
            "You are the coordinator of an operations crew. Break the request into ordered steps, each "
            "assigned to one agent. Respond with JSON only: "
            '{"steps":[{"agent":"<name>","task":"<what to do>"}]}.\n'
            f"Agents:\n{catalog}\n"
            "Typical incident order: monitor, log_analyst, triage, remediation, reporter. "
            "Always end with reporter."
        )
        try:
            resp = self.llm.complete(system, [{"role": "user", "content": request}], max_tokens=800)
            data = json.loads(re.search(r"\{.*\}", resp.text, re.S).group(0))
            steps = [s for s in data["steps"] if s.get("agent") in self.agents and s.get("task")]
            if steps:
                if steps[-1]["agent"] != "reporter":
                    steps.append({"agent": "reporter", "task": request})
                return steps
        except Exception:
            pass  # fall back to the default pipeline
        return [{"agent": a, "task": request} for a in DEFAULT_PIPELINE]

    # ---- execution -------------------------------------------------------
    def run(self, request: str) -> RunResult:
        result = RunResult()
        self.memory.audit("run_start", request=request, scenario=self.env.scenario)
        self.memory.post("user", "request", request)
        result.plan = self.make_plan(request)
        self.on_event("plan", result.plan)
        for step in result.plan:
            name = step["agent"]
            self.on_event("step_start", name, step["task"])
            out = self.agents[name].run(step["task"])
            result.outputs[name] = out
            self.on_event("step_done", name, out)
        result.report = result.outputs.get("reporter", "")
        result.outcome = self.memory.facts.get("outcome", "no action needed")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / f"report-{time.strftime('%Y%m%d-%H%M%S')}.md"
        path.write_text(result.report)
        result.report_path = str(path)
        self.memory.audit("run_end", outcome=result.outcome, report=result.report_path)
        return result
