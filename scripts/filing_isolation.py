#!/usr/bin/env python3
"""filing_isolation.py — keep a filing test off the machine's contract and daemon.

A test that files a candidate through `reflect` or `filing_engine` reads two
things beyond its scratch vault and engine state:

- **The filing contract.** `storage_rules` asks `agentmd rules --json`, and
  the daemon resolves the contract from `$AGENTM_STORAGE_RULES`, then from the
  vault its own config names, then from the copy built into it. CI builds a
  binary with no vault configured, so it answers with the shipped default. On
  a machine with agentm installed the same call answers with the operator's
  own `standards/storage-rules.md`, which can say anything.
- **The similarity shortlist.** `filing_engine.daemon_search` runs
  `agentmd search` against whatever vault the running daemon serves. On CI
  that fails and the shortlist is empty; on an installed machine it returns
  the operator's real notes as neighbours of a fixture's candidate.

`isolate_filing_module(globals())`, at the bottom of a test module, gives every
test in it the shipped contract and no shortlist, which is what CI already
sees. It pins `$AGENTM_STORAGE_RULES` to the shipped file and points
`$AGENTMD` at a path that does not exist. `storage_rules` reads `$AGENTMD`
once, when it is imported, and a test module imports it before any test runs,
so the contract still has a parser. `filing_engine` reads `$AGENTMD` on every
call, so its search finds no binary and returns nothing, as documented.

Pair it with `engine_state_isolation.isolate_module`, which moves the engine
state, cache and runner directories. This helper moves neither.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SHIPPED_RULES = Path(__file__).resolve().parent.parent / "daemon" / "internal" / "rules" / "storage-rules.default.md"

_WRAPPED = "_agentm_filing_isolated"


def isolate_filing_class(cls: type) -> type:
    """Give every test in `cls` the shipped contract and no daemon shortlist. Idempotent."""
    if cls.__dict__.get(_WRAPPED):
        return cls
    inner = cls.run

    def run(self, result=None):
        with tempfile.TemporaryDirectory(prefix="agentm-no-daemon-") as tmp:
            env = {"AGENTM_STORAGE_RULES": str(SHIPPED_RULES),
                   "AGENTMD": str(Path(tmp) / "no-agentmd-here")}
            with mock.patch.dict(os.environ, env):
                return inner(self, result)

    cls.run = run
    setattr(cls, _WRAPPED, True)
    return cls


def isolate_filing_module(namespace: dict) -> list:
    """Wrap every `TestCase` the module defines. Returns the class names governed."""
    governed = []
    for name, value in list(namespace.items()):
        if isinstance(value, type) and issubclass(value, unittest.TestCase):
            if value.__module__ != namespace.get("__name__"):
                continue
            isolate_filing_class(value)
            governed.append(name)
    return sorted(governed)
