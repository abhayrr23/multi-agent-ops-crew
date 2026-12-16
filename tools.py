"""Tool definitions the agents can call. Risky tools require human approval."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .env import OpsEnvironment


def is_unhealthy(m: dict) -> bool:
    return m["status"] != "healthy" or m["mem"] >= 90 or m["error_rate"] >= 5 or m["latency_ms"] >= 1000


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    fn: Callable[..., Any]
    risky: bool = False

    def to_api(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


def build_tools(env: OpsEnvironment) -> dict[str, Tool]:
    svc = {"type": "string", "description": "Service name: web, api, worker or db"}
    tools = [
        Tool("get_metrics", "Get health metrics (status, cpu, mem, error_rate, latency_ms, replicas) for all services or one.",
             _obj({"service": svc}), env.get_metrics),
        Tool("read_logs", "Read recent log lines for a service, optionally filtered by level (INFO, WARN, ERROR).",
             _obj({"service": svc, "level": {"type": "string"}, "limit": {"type": "integer"}}, ["service"]), env.read_logs),
        Tool("list_tickets", "List existing incident tickets.", _obj({}), env.list_tickets),
        Tool("create_ticket", "Open an incident ticket. severity is one of sev1, sev2, sev3.",
             _obj({"title": {"type": "string"}, "severity": {"type": "string"}, "body": {"type": "string"}},
                  ["title", "severity"]), env.create_ticket),
        Tool("restart_service", "Restart a service. RISKY: needs human approval.",
             _obj({"service": svc}, ["service"]), env.restart_service, risky=True),
        Tool("rollback_deploy", "Roll a service back to its previous release. RISKY: needs human approval.",
             _obj({"service": svc}, ["service"]), env.rollback_deploy, risky=True),
        Tool("scale_service", "Change a service's replica count (1-10). RISKY: needs human approval.",
             _obj({"service": svc, "replicas": {"type": "integer"}}, ["service", "replicas"]), env.scale_service, risky=True),
    ]
    return {t.name: t for t in tools}
