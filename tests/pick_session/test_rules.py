"""What the rules find for each tuning question, written down. Whoever changes how sessions are ranked sees here what
moved, and says in the change why that is better."""

from __future__ import annotations

import os
from pathlib import Path

from backread import evalset
from backread.index import connect, refresh
from backread.pick import pick, search

EVALS = Path(__file__).resolve().parents[2] / "evals"
KEPT = EVALS / "tune-rules.txt"


def test_PS_4_the_rules_find_what_they_found(tmp_path):
    sessions, questions = evalset.load(EVALS / "tune.json")
    index = tmp_path / "index.db"
    refresh(index, evalset.write_files(sessions, tmp_path / "projects"))
    db = connect(index)
    lines = []
    for question in questions:
        result = pick(index, question.text, question.asked_at)
        shown = " ".join(one.session_id[:8] for one in result.candidates) or "nothing"
        near = " ".join(one.session_id[:8] for one in result.near) or "nothing"
        lines += [f"{question.id}  {result.outcome}: {shown}, near: {near}"]
        for hit in search(db, question.text, question.asked_at):
            newer = f", newer: {hit.superseded_by[:8]}" if hit.superseded_by else ""
            names = f", names {' '.join(sorted(hit.names))}" if hit.names else ""
            lines.append(f"    {hit.session_id[:8]} {hit.score:.3f}, best passages {hit.passages[:3]}{names}{newer}")
    db.close()
    found = "\n".join(lines) + "\n"
    if os.environ.get("ACCEPT"):
        KEPT.write_text(found, encoding="utf-8")
    assert found == KEPT.read_text(encoding="utf-8"), "if this is meant to be: ACCEPT=1 pytest -k rules_find"
