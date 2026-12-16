# multi-agent-ops-crew
A crew of AI agents that detects, diagnoses and fixes production incidents. Coordinator + specialist agents with shared memory, audit log and human approval for risky actions. Works offline or with Claude.
irst release (Releases → Draft a new release)

Tag: v1.0.0
Title: v1.0.0: Initial release
Notes:

First public release of Multi Agent Ops Crew.

Features
- Coordinator + monitor, log_analyst, triage, remediation and reporter agents
- Human-in-the-loop approval for restart, rollback and scale actions
- Shared memory and audit log (output/audit.jsonl)
- Simulated environment with scenarios: memory_leak, bad_deploy, db_pool, healthy
- Offline demo mode and Claude (Anthropic API) mode
- Markdown incident reports
- Test suite (pytest)

Quick start: see the README.
Optional CI workflow

Create this file at .github/workflows/tests.yml to run the tests on every push:

yaml
name: tests
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt
      - run: python -m pytest -q
