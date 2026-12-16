"""Human-in-the-loop gate for risky actions."""
from __future__ import annotations

import json


class Approver:
    """mode: 'ask' (prompt a human), 'auto' (approve all), 'deny' (reject all)."""

    def __init__(self, mode: str = "ask"):
        if mode not in ("ask", "auto", "deny"):
            raise ValueError("mode must be ask, auto or deny")
        self.mode = mode

    def request(self, agent: str, tool: str, args: dict) -> bool:
        if self.mode == "auto":
            return True
        if self.mode == "deny":
            return False
        try:
            answer = input(f"\n  ⚠  {agent} wants to run {tool} {json.dumps(args)}\n     Approve? [y/N] ")
        except EOFError:
            return False
        return answer.strip().lower() in ("y", "yes")
