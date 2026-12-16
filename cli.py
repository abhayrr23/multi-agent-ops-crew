from __future__ import annotations

import argparse
import sys

from .approval import Approver
from .coordinator import Coordinator
from .env import SCENARIOS, OpsEnvironment
from .llm import make_llm

COLORS = {"monitor": "36", "log_analyst": "35", "triage": "33", "remediation": "31", "reporter": "32"}


def c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if sys.stdout.isatty() else text


def printer(event: str, *args):
    if event == "plan":
        print(c("\nPlan:", "1"))
        for i, s in enumerate(args[0], 1):
            print(f"  {i}. {s['agent']}")
    elif event == "step_start":
        print(c(f"\n▶ {args[0]}", COLORS.get(args[0], "0")))
    elif event == "step_done" and args[0] != "reporter":
        print("  " + args[1].replace("\n", "\n  "))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="crew", description="Multi Agent Ops Crew")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scenarios", help="List built-in incident scenarios")
    r = sub.add_parser("run", help="Run the crew against a scenario")
    r.add_argument("--scenario", default="memory_leak", choices=list(SCENARIOS))
    r.add_argument("--request", default="Check production health and fix any incident.")
    r.add_argument("--approve", default="ask", choices=["ask", "auto", "deny"], help="How to handle risky actions")
    r.add_argument("--mock", action="store_true", help="Force offline demo mode (no API calls)")
    r.add_argument("--model", default=None, help="Claude model override")
    r.add_argument("--out", default="output", help="Directory for the audit log and report")
    args = p.parse_args(argv)

    if args.cmd == "scenarios":
        for name, desc in SCENARIOS.items():
            print(f"{name:12} {desc}")
        return 0

    llm = make_llm(args.mock, args.model)
    mode = "offline demo mode" if llm.is_mock else f"Claude ({llm.model})"
    print(c(f"Multi Agent Ops Crew  |  scenario: {args.scenario}  |  {mode}", "1"))
    env = OpsEnvironment(args.scenario)
    crew = Coordinator(llm, env, Approver(args.approve), args.out, printer)
    res = crew.run(args.request)
    print(c("\n" + "=" * 60 + "\nFINAL REPORT\n" + "=" * 60, "1"))
    print(res.report)
    print(f"\nOutcome: {res.outcome}\nReport saved to {res.report_path}\nAudit log: {args.out}/audit.jsonl")
    return 0
