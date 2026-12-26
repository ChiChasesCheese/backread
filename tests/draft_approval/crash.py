"""Run one step of the flow in a process of its own and kill it, hard, at a named point."""

import os
import signal
import sys
from pathlib import Path

from backread import flow
from backread.flow import Flow, Looked
from backread.store import Store
from backread.terminal import Terminal

home, action, where = Path(sys.argv[1]), sys.argv[2], sys.argv[3]


def step(name: str) -> None:
    if name == where:
        os.kill(os.getpid(), signal.SIGKILL)


flow.step = step
one = Flow(Store(home / "flow.db"), Terminal(home / "thread.jsonl"), "chi", lambda q, s: Looked(), dict, settle=0)
if action == "approve":
    draft = one.store.draft(sys.argv[4])
    print(one.approve(draft.id, draft.digest, "chi")[0])
if action == "instead":
    print(one.instead("Ev1", sys.argv[4], "chi"))
    one.work()
one.deliver()
