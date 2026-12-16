"""A small simulated production environment the agents operate on."""
from __future__ import annotations

import copy

BASELINE = {
    "web": dict(status="healthy", cpu=22, mem=45, error_rate=0.2, latency_ms=90, replicas=2),
    "api": dict(status="healthy", cpu=35, mem=55, error_rate=0.3, latency_ms=120, replicas=3),
    "worker": dict(status="healthy", cpu=30, mem=50, error_rate=0.1, latency_ms=200, replicas=2),
    "db": dict(status="healthy", cpu=40, mem=60, error_rate=0.0, latency_ms=15, replicas=1),
}

SCENARIOS = {
    "memory_leak": "Worker service leaks memory and keeps getting OOM-killed.",
    "bad_deploy": "API release 2.4.1 introduced a bug that causes 5xx errors.",
    "db_pool": "Database connection pool is exhausted and queries are slow.",
    "healthy": "Everything is fine (the crew should find nothing to fix).",
}

TS = "2026-12-16T09:{m:02d}:{s:02d}Z"


def _line(i: int, level: str, svc: str, msg: str) -> str:
    return f"{TS.format(m=10 + i // 60, s=i % 60)} {level} {svc} {msg}"


class OpsEnvironment:
    def __init__(self, scenario: str = "memory_leak"):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown scenario '{scenario}'. Choose from: {', '.join(SCENARIOS)}")
        self.scenario = scenario
        self.services = copy.deepcopy(BASELINE)
        self.versions = {"api": "2.4.0", "web": "5.1.0", "worker": "1.9.2"}
        self.logs = {s: [_line(0, "INFO", s, "heartbeat ok")] for s in self.services}
        self.tickets: list[dict] = []
        self.actions: list[str] = []
        self._apply_fault()

    # ---- fault injection -------------------------------------------------
    def _apply_fault(self) -> None:
        s, L = self.services, self.logs
        if self.scenario == "memory_leak":
            s["worker"].update(status="degraded", cpu=88, mem=97, error_rate=12, latency_ms=3500)
            s["api"].update(latency_ms=450)
            L["worker"] += [
                _line(5, "WARN", "worker", "heap growth 40MB/min in job processor"),
                _line(9, "ERROR", "worker", "OOMKilled: container exceeded memory limit (restart count 6)"),
                _line(14, "ERROR", "worker", "job queue backlog at 18,402 messages"),
            ]
        elif self.scenario == "bad_deploy":
            self.versions["api"] = "2.4.1"
            s["api"].update(status="degraded", cpu=60, error_rate=31, latency_ms=600)
            s["web"].update(status="degraded", error_rate=9)
            L["api"] += [
                _line(3, "INFO", "api", "deploy 2.4.1 rolled out (previous 2.4.0)"),
                _line(6, "ERROR", "api", "NullPointerException in /checkout handler after deploy 2.4.1"),
                _line(8, "ERROR", "api", "HTTP 500 rate 31% on /checkout"),
            ]
            L["web"] += [_line(8, "WARN", "web", "upstream api returning 5xx")]
        elif self.scenario == "db_pool":
            s["db"].update(status="degraded", cpu=92, error_rate=8, latency_ms=2400)
            s["api"].update(status="degraded", error_rate=6, latency_ms=1800)
            L["db"] += [
                _line(4, "ERROR", "db", "connection pool exhausted (100/100 in use)"),
                _line(7, "WARN", "db", "slow query detected: 2.1s on orders table"),
            ]
            L["api"] += [_line(7, "ERROR", "api", "timeout acquiring database connection")]

    def _heal(self, *names: str) -> None:
        for n in names:
            self.services[n] = copy.deepcopy(BASELINE[n])
            self.logs[n].append(_line(30, "INFO", n, "recovered, metrics back to normal"))

    def _check(self, service: str) -> None:
        if service not in self.services:
            raise ValueError(f"Unknown service '{service}'. Known: {', '.join(self.services)}")

    # ---- read operations -------------------------------------------------
    def get_metrics(self, service: str | None = None) -> dict:
        if service:
            self._check(service)
            return {"services": {service: dict(self.services[service])}}
        return {"services": copy.deepcopy(self.services)}

    def read_logs(self, service: str, level: str | None = None, limit: int = 20) -> dict:
        self._check(service)
        lines = self.logs[service]
        if level:
            lines = [l for l in lines if f" {level.upper()} " in l]
        return {"service": service, "lines": lines[-limit:]}

    def list_tickets(self) -> dict:
        return {"tickets": list(self.tickets)}

    # ---- write operations ------------------------------------------------
    def create_ticket(self, title: str, severity: str, body: str = "") -> dict:
        t = {"id": f"OPS-{101 + len(self.tickets)}", "title": title, "severity": severity, "body": body}
        self.tickets.append(t)
        return t

    def restart_service(self, service: str) -> dict:
        self._check(service)
        self.actions.append(f"restart {service}")
        if self.scenario == "memory_leak" and service == "worker":
            self._heal("worker", "api")
            return {"ok": True, "message": "worker restarted; memory back to normal"}
        return {"ok": True, "message": f"{service} restarted; no change in health"}

    def rollback_deploy(self, service: str) -> dict:
        self._check(service)
        self.actions.append(f"rollback {service}")
        if service not in self.versions:
            return {"ok": False, "message": f"{service} has no versioned deploys"}
        old = self.versions[service]
        if self.scenario == "bad_deploy" and service == "api":
            self.versions["api"] = "2.4.0"
            self._heal("api", "web")
            return {"ok": True, "message": f"api rolled back {old} -> 2.4.0"}
        return {"ok": True, "message": f"{service} rollback requested; no previous bad release found"}

    def scale_service(self, service: str, replicas: int) -> dict:
        self._check(service)
        if not 1 <= int(replicas) <= 10:
            return {"ok": False, "message": "replicas must be between 1 and 10"}
        self.actions.append(f"scale {service} to {replicas}")
        self.services[service]["replicas"] = int(replicas)
        if self.scenario == "db_pool" and service == "db" and int(replicas) >= 3:
            self._heal("db", "api")
            self.services["db"]["replicas"] = int(replicas)
        return {"ok": True, "message": f"{service} scaled to {replicas} replicas"}
