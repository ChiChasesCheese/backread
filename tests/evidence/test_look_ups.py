"""EV-3: the same look-up always gives the same words back. So here is what those words are, for each of the four."""

from __future__ import annotations

import inspect
import json
import subprocess
from io import StringIO

import pytest
from evidence_tools import Shop

from backread import probe_server, probes
from backread.ledger import Ledger, place
from backread.probes import MAX_MATCHES, Refused, run

DAY = "2026-03-02"
# Settings that somebody may have, and that change what git prints.
COLOURFUL = {
    "color.ui": "always", "color.diff": "always", "color.grep": "always", "diff.noprefix": "true",
    "diff.mnemonicPrefix": "true", "diff.context": "0", "diff.renames": "copies", "diff.algorithm": "minimal",
    "log.date": "relative", "log.follow": "false", "grep.lineNumber": "false", "grep.column": "true",
    "grep.patternType": "fixed", "core.abbrev": "6", "format.pretty": "oneline",
}  # fmt: skip


@pytest.fixture(params=[{}, COLOURFUL], ids=["plain", "with settings of its own"])
def any_shop(shop, request, monkeypatch):
    for name in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(name, f"{DAY}T12:00:00Z")
    for name, value in request.param.items():
        shop.git("config", name, value)
    return shop


def refused(shop, probe: str, **args) -> str:
    with pytest.raises(Refused) as why:
        run(shop.open(), probe, args)
    return str(why.value)


def test_EV_3_read_file(any_shop):
    shop = any_shop
    text = "\n".join(f"line {n}" for n in range(1, 1001)) + "\n"
    shop.commit("start", **{"src/a.py": text, "src/deep/b.py": "x\n\ny", "empty.py": ""})
    (shop.root / "src" / "link").symlink_to("a.py")
    (shop.root / "src" / "picture").write_bytes(b"\x89PNG\0")
    shop.git("add", "-A")
    shop.git("commit", "-qm", "more")
    repo = shop.open()
    assert run(repo, "read_file", {"path": "src/a.py", "first": 3, "last": 4}) == (
        "3| line 3\n4| line 4\n… lines 5 to 1000 not shown"
    )
    assert run(repo, "read_file", {"path": "src/a.py", "first": -5, "last": 1}).startswith("1| line 1\n… lines 2 to")
    assert run(repo, "read_file", {"path": "src/a.py", "first": 999, "last": 9999}) == "999| line 999\n1000| line 1000"
    whole = run(repo, "read_file", {"path": "src/a.py"}).split("\n")
    assert whole[399:] == ["400| line 400", "… lines 401 to 1000 not shown"]
    assert run(repo, "read_file", {"path": "src/a.py", "last": 1000}).split("\n") == whole  # never more at once
    assert run(repo, "read_file", {"path": "src/deep/b.py"}) == "1| x\n2| \n3| y"
    assert run(repo, "read_file", {"path": "src"}) == "a folder:\na.py\ndeep/\nlink\npicture"
    assert run(repo, "read_file", {"path": "."}) == "a folder:\nempty.py\nsrc/"
    assert refused(shop, "read_file", path="src/a.py", first=1001) == "the file has 1000 lines"
    assert refused(shop, "read_file", path="empty.py") == "the file has 0 lines"
    assert refused(shop, "read_file", path="src/none.py") == "no such file at this commit"
    assert refused(shop, "read_file", path="src/link") == "that is a link, not a file; links are not followed"
    assert refused(shop, "read_file", path="src/picture") == "not a text file"


def test_EV_3_search_code(any_shop):
    shop = any_shop
    files = {"src/a.py": "first\n  retries = 5\nlast\n", "src/b.txt": "retries = 6", "c:d.py": f"retries{'!' * 400}"}
    shop.commit("start", **files, **{"many.md": "\n".join("so many" for _ in range(MAX_MATCHES + 3))})
    repo = shop.open()
    everywhere = f"c:d.py:1| retries{'!' * 293}\nsrc/a.py:2| retries = 5\nsrc/b.txt:1| retries = 6"
    assert run(repo, "search_code", {"pattern": "retries"}) == everywhere
    assert run(repo, "search_code", {"pattern": "retries = (5|7)"}) == "src/a.py:2| retries = 5"
    assert run(repo, "search_code", {"pattern": "retries", "glob": "src/*.txt"}) == "src/b.txt:1| retries = 6"
    assert run(repo, "search_code", {"pattern": "retries", "glob": "src/"}) == everywhere.split("\n", 1)[1]
    many = run(repo, "search_code", {"pattern": "so many"}).split("\n")
    assert many[0] == "many.md:1| so many" and many[-2:] == ["many.md:60| so many", "… 3 more matches not shown"]
    assert len(many) == MAX_MATCHES + 1
    for pattern in ("", "a\nb", "a\0b"):
        assert refused(shop, "search_code", pattern=pattern) == "give one line to search for"
    for glob in (":(top)*", ":!src"):
        assert refused(shop, "search_code", pattern="x", glob=glob) == ("give a plain file pattern, like *.py or src/")
    assert refused(shop, "search_code", pattern="(")  # in the words of this computer's own library


def test_EV_3_exactly_as_many_matches_as_fit(shop):
    shop.commit("start", **{"many.md": "so many\n" * MAX_MATCHES})
    assert run(shop.open(), "search_code", {"pattern": "so many"}).endswith(f"many.md:{MAX_MATCHES}| so many")


def test_EV_3_file_history(any_shop):
    shop = any_shop
    text = "".join(f"{n}\n" for n in range(30))
    first = shop.commit("start\ta tab", **{"old.py": text})
    shop.git("mv", "old.py", "new.py")
    second = shop.commit("another name", **{"new.py": text + "end\n"})
    for n in range(60):
        shop.git("commit", "-q", "--allow-empty", "-m", f"nothing {n}")
    third = shop.commit("the last one", **{"new.py": text + "END\n"})
    repo = shop.open()
    rows = [f"{third[:12]} {DAY} the last one", f"{second[:12]} {DAY} another name", f"{first[:12]} {DAY} start\ta tab"]
    assert run(repo, "file_history", {"path": "new.py"}).split("\n") == rows  # also under its old name
    assert run(repo, "file_history", {"path": "new.py", "limit": 2}).split("\n") == rows[:2]
    assert run(repo, "file_history", {"path": "new.py", "limit": -1}).split("\n") == rows[:1]
    assert refused(shop, "file_history", path="none.py") == "no commit in the current history touched that path"


def test_EV_3_a_history_has_a_limit(shop):
    for n in range(52):
        shop.commit(f"change {n}", app_py=f"x = {n}\n")
    repo = shop.open()
    assert len(run(repo, "file_history", {"path": "app.py"}).split("\n")) == 20
    assert len(run(repo, "file_history", {"path": "app.py", "limit": 500}).split("\n")) == 50


def test_EV_3_show_commit(any_shop):
    shop = any_shop
    text = "".join(f"{n}\n" for n in range(9))
    shop.commit("start", **{"a.py": text, "b.py": "x\n", "c.py": text * 9})
    shop.git("mv", "c.py", "d.py")
    commit = shop.commit("Five is six\n\nBecause.", **{"a.py": text.replace("5", "6"), "b.py": "y\n"})
    shop.git("checkout", "-q", "-b", "side", "HEAD~1")
    aside = shop.commit("aside", **{"b.py": "z\n"})
    shop.git("checkout", "-q", "main")
    repo = shop.open()
    b = "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-x\n+{}"
    head = f"in the history of the code being checked\n{commit}\n{DAY}\nFive is six\n\nBecause.\n\n\n"
    a = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -3,7 +3,7 @@\n 2\n 3\n 4\n-5\n+6\n 6\n 7\n 8"
    whole = run(repo, "show_commit", {"commit": commit[:7]})
    assert whole.startswith(f"{head}{a}\n{b.format('y')}\ndiff --git a/c.py b/c.py\ndeleted file mode 100644\n")
    assert "\nnew file mode 100644\n--- /dev/null\n+++ b/d.py\n" in whole and "\x1b" not in whole
    assert run(repo, "show_commit", {"commit": commit, "path": "b.py"}) == head + b.format("y")
    # A path is a name, not a pattern. Of a commit that did not touch it, git says nothing at all.
    assert run(repo, "show_commit", {"commit": commit, "path": "*.py"}) == head.split("\n")[0]
    said = run(repo, "show_commit", {"commit": aside})
    assert said.startswith(f"NOT in the history of the code being checked\n{aside}\n") and "+z" in said
    assert refused(shop, "show_commit", commit="0" * 40) == "no such commit in this repository"
    assert refused(shop, "show_commit", commit="abc") == "give a commit hash from file_history"
    assert refused(shop, "show_commit", commit=commit, path="../x") == (
        "give a path inside the repository, like src/app.py"
    )


def test_EV_3_another_repository_inside_and_one_that_is_too_slow(shop, monkeypatch):
    inner = Shop(shop.root / "inner")
    inner.commit("start", x_py="y = 1\n")
    shop.git("add", "inner")
    shop.commit("start", app_py="x = 1\n")
    assert refused(shop, "read_file", path="inner") == "that is another repository inside this one"
    repo = shop.open()

    def slow(command, **_):
        raise subprocess.TimeoutExpired(command, 20)

    monkeypatch.setattr(probes.subprocess, "run", slow)
    with pytest.raises(Refused, match=r"^that took too long; ask for less$"):
        run(repo, "file_history", {"path": "app.py"})


def test_EV_3_a_long_answer_is_cut(shop, monkeypatch):
    monkeypatch.setattr(probes, "MAX_CHARS", 30)
    shop.commit("start", app_py="a" * 28 + "\n", b_py="a" * 27 + "\n")
    assert run(shop.open(), "read_file", {"path": "app.py"}) == f"1| {'a' * 27}\n… cut here; ask for a smaller part"
    assert run(shop.open(), "read_file", {"path": "b.py"}) == f"1| {'a' * 27}"


def test_EV_3_the_server_speaks_as_claude_code_expects(shop, tmp_path, monkeypatch):
    """The whole conversation, line by line. The other tests start it as a program of its own."""
    commit = shop.commit("start", app_py="x = 1\n")
    said = [
        "not json",
        [1, 2],
        {"method": "notifications/initialized"},
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2030-01-01"}},
        {"id": 2, "method": "initialize"},
        {"id": 3, "method": "ping"},
        {"id": 4, "method": "tools/list"},
        {"id": 5, "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "app.py"}}},
        {"id": 6, "method": "tools/call", "params": {"name": "read_file", "arguments": ["app.py"]}},
        {"id": 7, "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "app.py"}}},
        {"id": 8, "method": "resources/list"},
    ]
    heard = StringIO()
    monkeypatch.setattr("sys.stdin", StringIO("".join(f"{s if isinstance(s, str) else json.dumps(s)}\n" for s in said)))
    monkeypatch.setattr("sys.stdout", heard)
    options = {"repo": shop.root, "commit": commit, "ledger": tmp_path / "ledger.db", "run": "r1", "max-calls": 2}
    monkeypatch.setattr("sys.argv", ["probe_server", *(f"--{name}={value}" for name, value in options.items())])
    probe_server.main()
    answers = [json.loads(line) for line in heard.getvalue().splitlines()]
    assert all(answer.pop("jsonrpc") == "2.0" for answer in answers)
    first, second, ping, tools, read, wrong, limit, other = answers
    server = {"capabilities": {"tools": {}}, "serverInfo": {"name": "probes", "version": "1"}}
    assert first == {"id": 1, "result": {"protocolVersion": "2030-01-01"} | server}
    assert second == {"id": 2, "result": {"protocolVersion": "2025-06-18"} | server}
    assert ping == {"id": 3, "result": {}}
    names = {tool["name"]: set(tool["inputSchema"]["properties"]) for tool in tools["result"]["tools"]}
    assert names == {name: set(inspect.signature(one).parameters) - {"repo"} for name, one in probes.PROBES.items()}
    assert read == {"id": 5, "result": {"content": [{"type": "text", "text": "[E1]\n1| x = 1"}], "isError": False}}
    assert wrong["result"]["isError"] and "[E2]\nrefused: wrong arguments" in wrong["result"]["content"][0]["text"]
    assert limit["result"] == {"content": [{"type": "text", "text": probe_server.LIMIT}], "isError": True}
    assert other == {"id": 8, "error": {"code": -32601, "message": "not offered here"}}
    entries = Ledger(tmp_path / "ledger.db", "r1").entries()
    assert [(e.probe, e.args, e.commit, e.refused) for e in entries.values()] == [
        ("read_file", {"path": "app.py"}, commit, False), ("read_file", {}, commit, True),
    ]  # fmt: skip


@pytest.mark.parametrize("odd", [
    {"name": "search_code", "arguments": {"pattern": "x", "glob": None}},
    {"name": "search_code", "arguments": {"pattern": "x", "glob": ["*.py", "*.ts"]}},
    {"name": "search_code", "arguments": {"pattern": "x", "glob": {"a": 1}}},
    {"name": "search_code", "arguments": {"pattern": "x", "glob": 5}},
    {"name": "search_code", "arguments": {"pattern": "x\ud800"}},
    {"name": "search_code", "arguments": {"pattern": "x" * 3_000_000}},
    {"name": "read_file", "arguments": {"path": "app.py", "first_line": 1.5}},
    {"name": "read_file\ud800", "arguments": {"path": "app.py"}},
    {"name": None}, {}, [1], "read_file", 7,
])  # fmt: skip
def test_EV_3_no_mistake_of_the_model_ends_the_server(shop, tmp_path, odd):
    """The mistake is refused and written down, and the call after it is answered."""
    commit = shop.commit("start", app_py="x = 1\n")
    ledger = Ledger(tmp_path / "ledger.db", "r1")
    good = {"name": "read_file", "arguments": {"path": "app.py"}}
    lines = [json.dumps({"id": n, "method": "tools/call", "params": one}) for n, one in enumerate([odd, good])]
    out = StringIO()
    probe_server.serve(probes.Repo(shop.root, commit), ledger, 9, lines, out)
    first, second = (json.loads(line)["result"] for line in out.getvalue().splitlines())
    assert first["isError"] and first["content"][0]["text"].startswith("[E1]\nrefused: ")
    assert second["content"][0]["text"] == "[E2]\n1| x = 1"
    assert [entry.refused for entry in ledger.entries().values()] == [True, False]


def test_EV_3_where_a_person_can_look(shop, tmp_path):
    """What stands beside every piece of evidence, in the draft and on the card."""
    shop.commit("start", app_py="x = 1\nretries = 1\n")
    fix = shop.commit("five times now", app_py="x = 1\nretries = 5\n")
    repo, ledger = shop.open(), Ledger(tmp_path / "ledger.db", "r1")
    day = shop.git("log", "-1", "--format=%cs").strip()

    def at(probe: str, quote: str, **args) -> str:
        return place(ledger.add(probe, args, repo.commit, run(repo, probe, args)), quote)

    assert at("read_file", "retries = 5", path="app.py") == "app.py:2"
    assert at("search_code", "retries = 5", pattern="retries") == "app.py:2"
    assert at("show_commit", "+retries = 5", commit=fix) == f"commit {fix[:10]} ({day})"
    assert at("file_history", "five times now", path="app.py") == f"commit {fix[:10]} ({day})"
    assert at("search_code", "no matches", pattern="quince") == "a search for quince"
    assert at("read_file", "not in it", path="app.py") == "app.py"


def test_EV_8_a_secret_that_was_looked_for_is_not_written_down(shop, tmp_path):
    shop.commit("start", app_py="x = 1\n")
    ledger = Ledger(tmp_path / "ledger.db", "r1")
    key = "sk_live_" + "a1b2c3d4" * 3
    for args in ({"pattern": key}, {"pattern": "x", "glob": [key]}, {"pattern": "x", "glob": ":x"}):
        assert probe_server.call(shop.open(), ledger, 9, "search_code", args)["isError"]
    assert [entry.args for entry in ledger.entries().values()] == [{}, {}, {"pattern": "x", "glob": ":x"}]


def test_EV_8_the_middle_of_a_key_in_a_commit(shop):
    """A commit shows three lines around a change. Of a long key that is neither its first line nor its last."""
    lines = [f"{'Ab+/9' * 12}{n:04}" for n in range(12)]
    lines[5] = "QyNTUxOQ" + "A" * 56  # keys have such lines too, and nothing about them looks like chance
    pem = "-----BEGIN PRIVATE KEY-----\n{}\n-----END PRIVATE KEY-----\n"
    hexes, name = "0123456789abcdef" * 4, "x" * 63
    shop.commit("start", key_pem=pem.format("\n".join(lines)), sums="a\n" + hexes + "\n" + name + "\n")
    lines[6] = lines[6].replace("9", "8")
    commit = shop.commit("a new key", key_pem=pem.format("\n".join(lines)), sums="b\n" + hexes + "\n" + name + "\n")
    said = run(shop.open(), "show_commit", {"commit": commit})
    assert "Ab+/" not in said
    [_, change] = said.split("@@ -5,7 +5,7 @@")
    shown = change.partition("diff --git")[0].split()
    assert set(shown) == {probes.MASK, f"-{probes.MASK}"} and len(shown) == 9  # also what git repeats behind the @@
    assert f"-a\n+b\n {hexes}\n {name}" in said  # a checksum is not a key


def test_the_repository_that_was_named_is_read_and_no_other(shop, tmp_path, monkeypatch):
    """In a git hook git says by itself which repository is meant, to every program that is started there."""
    shop.commit("start", app_py="ours\n")
    other = Shop(tmp_path / "other")
    other.commit("start", app_py="theirs\n")
    for name, value in (("GIT_DIR", other.root / ".git"), ("GIT_WORK_TREE", other.root)):
        monkeypatch.setenv(name, str(value))
    repo = shop.open()
    assert run(repo, "read_file", {"path": "app.py"}) == "1| ours" and repo.root == shop.root
