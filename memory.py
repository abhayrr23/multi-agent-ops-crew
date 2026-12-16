"""Shared memory (blackboard) plus an append-only audit log."""
from __future__ import annotations

import json
import time
from pathlib import Path


class SharedMemory:
    def __init__(self, audit_path: str | Path | None = None):
        self.entries: list[dict] = []
        self.facts: dict = {}
        self.audit_path = Path(audit_path) if audit_path else None
        if self.audit_path:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)

    def post(self, agent: str, kind: str, content: str) -> None:
        self.entries.append({"agent": agent, "kind": kind, "content": content})
        self.audit("memory_post", agent=agent, kind=kind, content=content)

    def context(self, max_chars: int = 6000) -> str:
        text = "\n".join(f"[{e['agent']}] {e['content']}" for e in self.entries)
        return text[-max_chars:] if text else "(nothing yet)"

    def audit(self, event: str, **data) -> None:
        if not self.audit_path:
            return
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **data}
        with self.audit_path.open("a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
