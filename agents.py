"""Specialist agents. Each has its own role, tool set, and an offline (scripted) behaviour."""
from __future__ import annotations

import json

from .tools import is_unhealthy

MAX_TURNS = 8


class Agent:
    name = "agent"
    role = ""
    instructions = ""
    tool_names: tuple = ()

    def __init__(self, llm, all_tools, memory, approver):
        self.llm = llm
        self.tools = {n: all_tools[n] for n in self.tool_names}
        self.memory = memory
        self.approver = approver

    # ---- shared plumbing -------------------------------------------------
    def system_prompt(self) -> str:
        return (
            f"You are the {self.name} in a multi-agent operations crew. {self.role}\n\n{self.instructions}\n\n"
            "Be concise. Finish with a short plain-text summary of your findings or actions for the next agent."
        )

    def call_tool(self, name: str, args: dict) -> dict:
        if name not in self.tools:
            return {"error": f"{self.name} is not allowed to use {name}"}
        tool = self.tools[name]
        if tool.risky:
            ok = self.approver.request(self.name, name, args)
            self.memory.audit("approval", agent=self.name, tool=name, args=args, approved=ok)
            if not ok:
                return {"error": "Action denied by human approver", "denied": True}
        try:
            result = tool.fn(**args)
        except Exception as e:  # tool errors go back to the agent, not up the stack
            result = {"error": str(e)}
        self.memory.audit("tool_call", agent=self.name, tool=name, args=args, result=result)
        return result

    def run(self, task: str) -> str:
        self.memory.audit("agent_start", agent=self.name, task=task)
        out = self._run_mock(task) if self.llm.is_mock else self._run_llm(task)
        self.memory.post(self.name, "result", out)
        return out

    def _run_llm(self, task: str) -> str:
        prompt = f"Shared context from the crew so far:\n{self.memory.context()}\n\nYour task: {task}"
        messages = [{"role": "user", "content": prompt}]
        defs = [t.to_api() for t in self.tools.values()] or None
        for _ in range(MAX_TURNS):
            resp = self.llm.complete(self.system_prompt(), messages, defs)
            messages.append({"role": "assistant", "content": resp.content})
            if not resp.tool_calls:
                return resp.text or "(no output)"
            results = []
            for c in resp.tool_calls:
                out = self.call_tool(c["name"], c["input"])
                results.append({"type": "tool_result", "tool_use_id": c["id"], "content": json.dumps(out)})
            messages.append({"role": "user", "content": results})
        return "Stopped: reached the maximum number of tool-use turns."

    def _run_mock(self, task: str) -> str:
        calls = self.scripted_calls(task)
        results = [self.call_tool(n, a) for n, a in calls]
        return self.scripted_summary(task, calls, results)

    # ---- offline behaviour (overridden) ----------------------------------
    def scripted_calls(self, task: str) -> list:
        return []

    def scripted_summary(self, task: str, calls: list, results: list) -> str:
        return "Done."


class MonitorAgent(Agent):
    name = "monitor"
    role = "You watch service health and decide which services are unhealthy."
    instructions = (
        "Call get_metrics. A service is unhealthy if status is not healthy, mem >= 90, error_rate >= 5 "
        "or latency_ms >= 1000. List the unhealthy services with their key numbers."
    )
    tool_names = ("get_metrics",)

    def scripted_calls(self, task):
        return [("get_metrics", {})]

    def scripted_summary(self, task, calls, results):
        services = results[0]["services"]
        bad = {n: m for n, m in services.items() if is_unhealthy(m)}
        self.memory.facts["metrics"] = services
        self.memory.facts["unhealthy"] = list(bad)
        if not bad:
            return "All services healthy. No anomalies detected."
        parts = [f"{n} (status={m['status']}, mem={m['mem']}%, errors={m['error_rate']}%, latency={m['latency_ms']}ms)"
                 for n, m in bad.items()]
        return "Unhealthy services: " + "; ".join(parts)


class LogAnalystAgent(Agent):
    name = "log_analyst"
    role = "You find root causes by reading logs of unhealthy services."
    instructions = (
        "Read ERROR and WARN logs for the unhealthy services named in the shared context. State the most likely "
        "root cause, the affected service, and the fix: restart_service, rollback_deploy or scale_service."
    )
    tool_names = ("read_logs",)

    RULES = [
        ("OOMKilled", "memory leak causing OOM kills", "restart_service"),
        ("after deploy", "bad release that broke a request handler", "rollback_deploy"),
        ("pool exhausted", "database connection pool exhaustion", "scale_service"),
    ]

    def scripted_calls(self, task):
        return [("read_logs", {"service": s, "level": "ERROR", "limit": 10})
                for s in self.memory.facts.get("unhealthy", [])]

    def scripted_summary(self, task, calls, results):
        if not calls:
            return "No unhealthy services to investigate."
        for needle, cause, fix in self.RULES:
            for (_, args), res in zip(calls, results):
                if any(needle in line for line in res.get("lines", [])):
                    svc = args["service"]
                    fix_args = {"service": svc}
                    if fix == "scale_service":
                        fix_args["replicas"] = 3
                    self.memory.facts["diagnosis"] = {"service": svc, "cause": cause, "fix": fix, "args": fix_args}
                    return f"Root cause: {cause} on {svc}. Recommended fix: {fix} {json.dumps(fix_args)}."
        return "Could not determine a root cause from the logs. Recommend escalating to a human."


class TriageAgent(Agent):
    name = "triage"
    role = "You open and prioritise incident tickets."
    instructions = (
        "If there is an incident, check list_tickets to avoid duplicates, then create_ticket with severity "
        "sev1 (service down or error rate >= 25%), sev2 (degraded) or sev3 (minor). Include the root cause in the body."
    )
    tool_names = ("list_tickets", "create_ticket")

    def scripted_calls(self, task):
        facts = self.memory.facts
        if not facts.get("unhealthy"):
            return []
        metrics = facts["metrics"]
        worst = max(metrics[s]["error_rate"] for s in facts["unhealthy"])
        down = any(metrics[s]["status"] == "down" for s in facts["unhealthy"])
        sev = "sev1" if down or worst >= 25 else "sev2"
        d = facts.get("diagnosis")
        title = f"[{sev}] {d['cause']} on {d['service']}" if d else f"[{sev}] Degradation in {', '.join(facts['unhealthy'])}"
        facts["severity"] = sev
        return [("create_ticket", {"title": title, "severity": sev, "body": self.memory.context()})]

    def scripted_summary(self, task, calls, results):
        if not results:
            return "No incident, so no ticket was opened."
        t = results[0]
        return f"Opened ticket {t['id']} ({t['severity']}): {t['title']}"


class RemediationAgent(Agent):
    name = "remediation"
    role = "You fix incidents safely."
    instructions = (
        "Apply ONLY the fix recommended by the log analyst in the shared context, using one tool call. "
        "Risky actions need human approval; if denied, do not retry, say so. Afterwards call get_metrics to verify recovery."
    )
    tool_names = ("restart_service", "rollback_deploy", "scale_service", "get_metrics")

    def scripted_calls(self, task):
        d = self.memory.facts.get("diagnosis")
        if not d:
            return []
        return [(d["fix"], d["args"]), ("get_metrics", {})]

    def scripted_summary(self, task, calls, results):
        if not calls:
            return "No remediation needed or possible; nothing was changed."
        d = self.memory.facts["diagnosis"]
        if results[0].get("denied"):
            self.memory.facts["outcome"] = "denied"
            return f"Fix ({d['fix']} on {d['service']}) was DENIED by the human approver. Escalate to on-call."
        still_bad = [n for n, m in results[1]["services"].items() if is_unhealthy(m)]
        if still_bad:
            self.memory.facts["outcome"] = "unresolved"
            return f"Applied {d['fix']} on {d['service']}, but still unhealthy: {', '.join(still_bad)}."
        self.memory.facts["outcome"] = "resolved"
        return f"Applied {d['fix']} on {d['service']}: {results[0]['message']}. All services healthy."


class ReporterAgent(Agent):
    name = "reporter"
    role = "You write the final incident report for humans."
    instructions = (
        "Write a short Markdown report with sections: Summary, Timeline, Root Cause, Actions Taken, Outcome, "
        "Follow-ups. Use only facts from the shared context."
    )
    tool_names = ()

    def scripted_summary(self, task, calls, results):
        f = self.memory.facts
        lines = ["# Incident Report", "", "## Summary", task, "", "## Timeline"]
        lines += [f"- **{e['agent']}**: {e['content']}" for e in self.memory.entries if e["agent"] != self.name]
        d = f.get("diagnosis")
        lines += ["", "## Root Cause", d["cause"] + f" (service: {d['service']})" if d else "None identified."]
        lines += ["", "## Outcome", f"{f.get('outcome', 'no action needed')}"]
        lines += ["", "## Follow-ups"]
        if d:
            lines += ["- Add an alert for this failure mode", "- Schedule a post-incident review"]
        else:
            lines += ["- None"]
        return "\n".join(lines)


AGENT_CLASSES = [MonitorAgent, LogAnalystAgent, TriageAgent, RemediationAgent, ReporterAgent]
