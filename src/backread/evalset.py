"""Load a question set and lay its sessions out as real Claude Code files.

The evaluation goes through the same reader and index a person's own files do.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    text: str
    asked_at: datetime
    gold: frozenset[str]
    kind: str


def load(path: Path) -> tuple[list[dict], list[Question]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = [
        Question(q["id"], q["text"], datetime.fromisoformat(q["asked_at"]), frozenset(q["gold"]), q["kind"])
        for q in data["questions"]
    ]
    return data["sessions"], questions


def write_files(sessions: list[dict], root: Path) -> list[Path]:
    """One .jsonl per session, turns spread evenly between its start and end."""
    paths = []
    for session in sessions:
        folder = root / session["project"].replace("/", "-")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{session['id']}.jsonl"
        started, ended = (datetime.fromisoformat(session[k]) for k in ("started", "ended"))
        step = (ended - started) / max(1, len(session["turns"]) - 1)
        with path.open("w", encoding="utf-8") as out:
            for n, turn in enumerate(session["turns"]):
                if turn["role"] == "tool":
                    kind, content = "user", [{"type": "tool_result", "tool_use_id": f"t{n}", "content": turn["text"]}]
                elif turn["role"] == "user":
                    kind, content = "user", turn["text"]
                else:
                    kind, content = "assistant", [{"type": "text", "text": turn["text"]}]
                record = {
                    "type": kind,
                    "sessionId": session["id"],
                    "cwd": f"/work/{session['project']}",
                    "timestamp": (started + step * n).isoformat(),
                    "isSidechain": False,
                    "message": {"role": kind, "content": content},
                }
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
        paths.append(path)
    return paths
