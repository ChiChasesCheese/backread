"""Which repository a past session was about, and what the owner sees of it: changes/010, specs/where."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from approval_tools import says
from slack_tools import buttons, mention, press

from backread import look as look_module
from backread import probes
from backread.cli import main, show
from backread.index import stored
from backread.look import Look, update
from backread.model import Session
from backread.sessions import read_session
from backread.store import Sending
from backread.terminal import full_view
from backread.where import Where, worked_in

NOW = datetime.now(UTC)
QUOTE = "It fails because retries = 1."


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(mode=0o700)
    return tmp_path / "home"


@pytest.fixture
def code(tmp_path, shop) -> Path:
    """~/code, not a repository itself, with the repositories shop and tools in it."""
    shop.commit("start", app_py="retries = 5\n", src__pay_py="limit = 3\n")
    subprocess.run(["git", "init", "-q", str(tmp_path / "tools")], check=True)
    return tmp_path


@pytest.fixture
def worked(desk):
    """A session that began in one folder and made these tool calls."""

    def one(began: Path, *calls: dict, name="old", said=QUOTE, stayed: Path | None = None) -> Path:
        path = desk.session(name, NOW - timedelta(days=2), ("user", "kiosk QX-77"), ("assistant", said), cwd=str(began))
        with path.open("a", encoding="utf-8") as out:
            for n, given in enumerate(calls):
                block = {"type": "tool_use", "id": f"t{n}", "name": "Any", "input": given}
                record = {"type": "assistant", "sessionId": name, "cwd": str(stayed or began)}
                out.write(
                    json.dumps(
                        record | {"timestamp": NOW.isoformat(), "message": {"role": "assistant", "content": [block]}}
                    )
                    + "\n"
                )
        return path

    return one


@pytest.mark.parametrize(
    "calls",
    [
        [{"file_path": "{shop}/src/pay.py"}, {"file_path": "{shop}/app.py"}, {"file_path": "{tools}/x.py"}],
        [{"path": "{shop}", "pattern": "retries"}],
        [{"command": "cd {shop} && make test"}],
        [{"command": 'git -C "{shop}" log'}, {"command": "echo cd tools"}],
        [{"command": "grep -rn retries {shop}/src/ | head > /dev/null"}, {"command": 'cd - && cd "$TOOLS"'}],
        [{"command": "cd - && cd {shop}/src && make test"}],
        [{"command": "cat > run.sh <<'EOF'\ncd {tools}\nEOF"}, {"file_path": "{shop}/app.py"}],
        [{"command": "cd shop/src"}],
        [{"file_path": "{shop}/gone/since/then.py"}],
        [{"notebook_path": "{shop}/a.ipynb"}],
    ],
)
def test_WH_1_the_files_it_touched_say_where_it_worked(code, shop, worked, calls):
    named = [{k: v.format(shop=shop.root, tools=code / "tools") for k, v in one.items()} for one in calls]
    found = worked_in(read_session(worked(code, *named)))
    assert (found.repo, found.began) == (shop.root, None)


def test_WH_1_a_path_from_the_home_folder(code, shop, worked, monkeypatch):
    monkeypatch.setenv("HOME", str(code))
    found = worked_in(read_session(worked(Path("/"), {"command": f"cd ~/{shop.root.name}/src && ls"})))
    assert found.repo == shop.root


def test_WH_1_where_it_began_goes_first_when_that_is_a_repository(code, shop, worked):
    away = [{"file_path": f"{code}/tools/{n}.py"} for n in range(9)]
    found = worked_in(read_session(worked(shop.root / "src", *away)))
    assert (found.repo, found.began) == (shop.root, shop.root)


def test_WH_1_nor_does_a_repository_inside_it_take_its_place(code, shop, worked):
    """An old worktree, a submodule, a dependency: the session was still about the one it was started in."""
    inside = shop.root / ".claude" / "worktrees" / "fix"
    shop.git("worktree", "add", "-q", str(inside))
    away = [{"file_path": f"{inside}/{n}.py"} for n in range(9)]
    assert worked_in(read_session(worked(shop.root, *away))) == Where(shop.root, shop.root, worktrees=(inside,))


@pytest.fixture
def worktree(code, shop):
    """Make a worktree of shop, on a branch of its own, some commits further on."""

    def one(folder: Path, commits: int = 0) -> Path:
        shop.git("worktree", "add", "-q", "-b", folder.name, str(folder))
        for n in range(commits):
            shop.git("-C", str(folder), "commit", "-q", "--allow-empty", "-m", f"step {n}")
        return folder

    return one


@pytest.mark.parametrize("folder", ["fix", "{shop}/.claude/worktrees/fix"])
def test_WH_6_a_session_started_in_a_worktree_was_about_its_repository(code, shop, worked, worktree, folder):
    fix = worktree(code / folder.format(shop=shop.root))
    away = [{"file_path": f"{code}/tools/{n}.py"} for n in range(9)]
    for began in (fix, fix / "src"):
        found = worked_in(read_session(worked(began, *away)))
        assert (found.repo, found.began, found.worktrees) == (shop.root, fix, (fix,))


def test_WH_6_so_was_one_started_in_a_home_folder_that_is_a_worktree(code, shop, worked, worktree, monkeypatch):
    home = worktree(code / "me")
    monkeypatch.setenv("HOME", str(home))
    assert worked_in(read_session(worked(home))) == Where(shop.root, home, worktrees=(home,))


def test_WH_6_what_has_no_other_folder_to_look_in_stays_what_it_is(code, shop, worked):
    subprocess.run(["git", "clone", "-q", "--bare", str(shop.root), str(code / "shop.git")], check=True)
    subprocess.run(
        ["git", "-C", str(code / "shop.git"), "worktree", "add", "-q", "-b", "new", str(code / "bare")],
        check=True, capture_output=True,
    )  # fmt: skip
    with_file = ["-c", "protocol.file.allow=always"]
    subprocess.run(
        ["git", *with_file, "submodule", "--quiet", "add", str(shop.root), "part"], cwd=code / "tools", check=True
    )
    for folder in (code / "bare", code / "tools" / "part"):
        assert worked_in(read_session(worked(folder))) == Where(folder, folder)


@pytest.mark.parametrize("no_code", ["bare", "said to be bare", "no commit"])
def test_WH_6_a_repository_with_nothing_to_look_at_leaves_the_worktree(code, shop, worked, worktree, no_code):
    """`git clone --bare shop proj/.git` is a common way to have worktrees only."""
    if no_code == "bare":
        subprocess.run(["git", "clone", "-q", "--bare", str(shop.root), str(code / "proj" / ".git")], check=True)
        fix = code / "proj" / "fix"
        subprocess.run(["git", "-C", str(code / "proj"), "worktree", "add", "-q", "-b", "fix", str(fix)], check=True)
    else:
        fix = worktree(code / "fix")
        shop.git(*(["checkout", "-q", "--orphan", "fresh"] if no_code == "no commit" else ["config", "core.bare", "1"]))
    assert worked_in(read_session(worked(fix))) == Where(fix, fix)
    assert worked_in(read_session(worked(code, {"file_path": f"{fix}/app.py"}))).repo == fix


def test_WH_6_a_worktree_may_say_where_it_belongs_from_where_it_is(code, shop, worked, worktree):
    fix = worktree(code / "fix")
    (fix / ".git").write_text("gitdir: ../shop/.git/worktrees/fix\n")
    assert worked_in(read_session(worked(fix))).repo == shop.root
    (fix / ".git").write_bytes(b"gitdir: /\xff\xfe/.git/worktrees/fix\n")
    assert worked_in(read_session(worked(fix))).repo == fix


def test_WH_6_only_its_own_worktrees_are_named(code, shop, worked, worktree, monkeypatch):
    other = code / "tools"
    for args in (["commit", "-q", "--allow-empty", "-m", "x"], ["worktree", "add", "-q", "-b", "b", str(code / "b")]):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *args], cwd=other, check=True)
    fix = worktree(code / "fix")
    calls = [{"file_path": f"{one}/{n}.py"} for one in (shop.root, fix, fix, code / "b") for n in range(2)]
    assert worked_in(read_session(worked(code, *calls))).worktrees == (fix,)


def test_WH_6_nor_is_a_worktree_whose_repository_moved_away_taken_for_another(code, shop, worked, worktree):
    fix = worktree(code / "fix")
    shop.root.rename(code / "elsewhere")
    assert worked_in(read_session(worked(fix))) == Where(fix, fix)
    (code / "elsewhere").rename(shop.root)
    shutil.rmtree(shop.root / ".git")  # it has become a folder of a larger one
    who = ["-c", "user.name=a", "-c", "user.email=a@b.c"]
    for args in (["init", "-q"], [*who, "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *args], cwd=code, check=True)
    assert worked_in(read_session(worked(fix))) == Where(fix, fix)


def test_WH_1_a_home_folder_that_is_a_repository_says_nothing(code, shop, worked, monkeypatch):
    monkeypatch.setenv("HOME", str(code))
    subprocess.run(["git", "init", "-q", str(code)], check=True)
    assert worked_in(read_session(worked(code, {"file_path": f"{shop.root}/app.py"}))).repo == shop.root
    assert worked_in(read_session(worked(code, {"file_path": f"{code}/.zshrc"}))) == Where(code, code, of=1)
    assert worked_in(read_session(worked(code / "photos", {"file_path": f"{code}/photos/a.py"}))).repo is None


def test_WH_1_worktrees_and_links_count_as_the_repository_they_are(code, shop, worked):
    for name in ("one", "two"):
        shop.git("worktree", "add", "-q", str(code / name))
    (code / "link").symlink_to(shop.root)
    files = [code / folder / f"{n}.py" for folder in ("one", "two", "link") for n in range(3)]
    files += [code / "tools" / f"{n}.py" for n in range(4)]
    found = worked_in(read_session(worked(code, *({"file_path": str(file)} for file in files))))
    assert found.repo == shop.root and dict(found.opened) == {shop.root: 9, code / "tools": 4}


def test_WH_1_where_it_stayed_counts_too(code, shop, worked):
    """It went into shop once and ran everything from there. Only `cwd` on each line shows it."""
    path = worked(code, *[{"command": "make test"}] * 5, {"file_path": f"{code}/tools/x.py"}, stayed=shop.root)
    assert dict(worked_in(read_session(path)).opened) == {shop.root: 5, code / "tools": 1}


def test_WH_1_many_folders_of_one_repository_are_added_up(code, shop, worked):
    calls = [{"file_path": f"{shop.root}/part{n}/a.py"} for n in range(60)]
    calls += [{"file_path": f"{code}/tools/{n}.py"} for n in range(35)]
    assert worked_in(read_session(worked(code, *calls))).repo == shop.root


def test_WH_1_what_would_be_a_guess_is_nothing(code, shop, worked):
    def found(*files):
        return worked_in(read_session(worked(code, *({"file_path": str(code / file)} for file in files))))

    assert found() == Where(None)
    assert found("shop/a.py", "tools/a.py").repo is None, "level"
    moved = [f"moved-away/{n}.py" for n in range(3)]
    assert found(*moved, "tools/a.py", "tools/b.py").repo is None, "the real one is gone"
    assert found(*["notes.txt"] * 50, "tools/a.py").repo is None, "it hardly looked at any"
    assert found(*["notes.txt"] * 3, "tools/a.py").repo == code / "tools"


def test_WH_1_where_the_line_is(code, shop, worked):
    def found(*files):
        return worked_in(read_session(worked(code, *({"file_path": str(code / file)} for file in files)))).repo

    assert found("tools/a.py", *["notes.txt"] * 4) == code / "tools", "one of five is a fifth"
    assert found("tools/a.py", *["notes.txt"] * 5) is None, "one of six is not"
    three = ["tools/a.py", "tools/b.py", "tools/c.py"]
    assert found(*three, "gone/1.py", "gone/2.py") == code / "tools"
    assert found(*three, "gone/1.py", "gone/2.py", "went/1.py") is None, "as many are gone, from two folders"


def test_WH_1_only_being_somewhere_else_than_at_the_start_says_something(code, shop, worked):
    opened = [{"file_path": f"{shop.root}/app.py"}] * 2
    assert worked_in(read_session(worked(code, *opened, *[{"command": "date"}] * 20))).repo == shop.root


def test_WH_1_what_is_said_before_a_call_does_not_hide_it(code, shop, worked):
    path = worked(code, {"file_path": f"{shop.root}/app.py"})
    *before, last = path.read_text().splitlines()
    record = json.loads(last)
    more = [{"type": "text", "text": "Let me look."}, "odd", {"type": "tool_use", "input": None}]
    record["message"]["content"] = [*more, *record["message"]["content"]]
    path.write_text("\n".join([*before, json.dumps(record)]) + "\n")
    assert worked_in(read_session(path)).repo == shop.root


def test_WH_1_a_repository_inside_another_is_its_own(code, shop, worked):
    inside = shop.root / "vendor" / "part"
    kept = shop.root / ".git" / "modules" / "part"
    kept.parent.mkdir()
    subprocess.run(["git", "init", "-q", f"--separate-git-dir={kept}", str(inside)], check=True)
    assert worked_in(read_session(worked(code, {"file_path": f"{inside}/a.py"}))).repo == inside


def test_WH_1_an_odd_path_spoils_nothing(home, desk, code, shop, worked):
    odd = [
        {"path": "x" * 300},
        {"file_path": f"{code}/\ud800/a.py"},
        {"path": "a\x00b"},
        {"path": "/root/" + "y/" * 3000},
    ]
    worked(code, *odd, {"file_path": f"{shop.root}/app.py"}, {"file_path": f"{shop.root}/b.py"})
    update(home, desk.root)
    assert worked_in(stored(home / "index.db", "old")).repo == shop.root


def answers(play, **more) -> None:
    proof = [{"entry": "E1", "quote": "retries = 5"}]
    old = {"text": "It tries only once", "quote": "because retries = 1", "recheck": "", "claim": "C1"}
    play.will(
        ("read_file", {"path": "app.py"}), claims=[old | {"now": "changed", "evidence": proof}],
        verdicts=[{"candidate": "A", "answers": "yes", "quote": QUOTE, "reason": "same"}],
        sentences=[{"text": "It retries five times now.", "facts": ["F1"]}], **more,
    )  # fmt: skip


@pytest.fixture
def look(home, desk, play):
    def one(**where) -> Look:
        return Look(home, desk.root, play.claude, play.claude, show, **where)

    return one


def test_WH_1_the_owner_is_told_how_it_was_found(look, code, shop, worked, play):
    answers(play)
    worked(code, {"file_path": f"{shop.root}/app.py"}, {"path": str(shop.root)}, {"file_path": f"{code}/tools/x.py"})
    found = look(otherwise=code / "tools")("kiosk QX-77 again?", None)
    assert found.repo == str(shop.root)
    counted = (
        f"It opened something 3 times, 2 of them in {shop.root}, so I looked in {shop.root}. "
        f"The others: 1 in {code}/tools."
    )
    assert f"Where it was started does not show which repository it was about. {counted}" in found.aside


def test_WH_6_the_repository_is_looked_in_and_not_the_old_copy(look, code, shop, worked, worktree, play):
    """A worktree left behind still says what was true then. That is what must not be passed on."""
    fix = worktree(code / "fix")
    now = shop.commit("since then", app_py="retries = 5  # was 1\n")
    answers(play)
    worked(fix)
    found = look()("kiosk QX-77 again?", None)
    assert (found.repo, found.report.commit) == (str(shop.root), now)
    assert f"It was started in {fix}, a worktree of {shop.root}, so I looked in {shop.root}." in found.aside
    assert "not in what I looked at" not in found.aside


@pytest.mark.parametrize("how", ["began", "opened", "both"])
def test_WH_7_the_owner_is_told_what_only_the_worktree_has(look, code, shop, worked, worktree, play, how):
    one, two = worktree(code / "one", 1), worktree(code / "two", 2)
    answers(play)
    calls = [{"file_path": f"{two}/app.py"}, {"file_path": f"{two}/b.py"}, {"file_path": f"{one}/app.py"}]
    if how == "began":
        worked(one)
    else:
        worked(code if how == "opened" else shop.root, *calls)
    aside = look()("kiosk QX-77 again?", None).aside
    assert f"{one} has 1 commit that is not in what I looked at, so this may not be true there." in aside
    assert (f"{two} has 2 commits that are not in what I looked at, so" in aside) == (how != "began")
    assert (f"3 of them in {shop.root} or its worktrees, so I looked in {shop.root}." in aside) == (how == "opened")


def test_WH_7_none_is_left_out(look, code, shop, worked, worktree, play):
    answers(play)
    names = ["gone", "same", "a", "b", "c", "d", "e", "f"]
    made = [worktree(code / name, name not in ("gone", "same")) for name in names]
    worked(code, *({"file_path": f"{one}/app.py"} for one in made))
    shutil.rmtree(shop.root / ".git" / "worktrees" / "gone")  # git no longer knows it; the folder is still there
    aside = look()("kiosk QX-77 again?", None).aside
    assert [name for name in names if f"{code}/{name} has 1 commit" in aside] == ["a", "b", "c", "d"]
    assert "The same goes for 2 more of its worktrees." in aside


def test_WH_7_not_being_able_to_count_is_said_and_costs_one_try(look, code, shop, worked, worktree, play, monkeypatch):
    answers(play)
    made = [worktree(code / name, 1) for name in ("a", "b", "c")]
    worked(code, *({"file_path": f"{one}/app.py"} for one in made))
    real, tried = probes._git, []

    def slow(root, *args, **more):
        if args[0] == "rev-list":
            tried.append(args)
            raise probes.Refused("that took too long; ask for less")
        return real(root, *args, **more)

    monkeypatch.setattr(probes, "_git", slow)
    aside = look()("kiosk QX-77 again?", None).aside
    assert "I could not tell whether its other worktrees have commits that are not in what I looked at." in aside
    assert len(tried) == 1


def test_WH_7_a_worktree_that_is_gone_spoils_nothing(look, code, shop, worked, worktree, play):
    answers(play)
    fix = worktree(shop.root / ".claude" / "worktrees" / "fix", 1)
    worked(fix, {"file_path": f"{fix}/app.py"})
    shop.git("worktree", "remove", str(fix))
    found = look()("kiosk QX-77 again?", None)
    assert found.repo == str(shop.root) and "not in what I looked at" not in found.aside
    assert f"It was started in {fix}, which is gone. That was in {shop.root}, so I looked there." in found.aside


def test_WH_7_nor_does_one_that_git_has_forgotten(look, code, shop, worked, worktree, play):
    answers(play)
    fix = worktree(code / "fix", 1)
    worked(fix)
    shutil.rmtree(shop.root / ".git" / "worktrees")
    found = look()("kiosk QX-77 again?", None)
    assert found.repo == str(shop.root) and found.report and "not in what I looked at" not in found.aside


@pytest.mark.parametrize("how", ["repo", "otherwise", "began"])
def test_WH_4_the_repository_is_named_however_it_was_found(look, code, shop, worked, play, how):
    answers(play)
    worked(shop.root)
    found = look(**({how: shop.root} if how != "began" else {}))(
        "kiosk QX-77 again?", "" if how == "otherwise" else None
    )
    assert f"I looked in {shop.root}" in found.aside


def test_WH_1_the_default_is_used_and_said_when_the_session_does_not_show_it(look, code, shop, worked, play):
    answers(play)
    worked(code)
    found = look(otherwise=shop.root)("kiosk QX-77 again?", None)
    assert found.repo == str(shop.root) and f"so I looked in {shop.root}" in found.aside


A, B = Path("/code/a"), Path("/code/b")
UNKNOWN = "Where it was started does not show which repository it was about. It opened something"
SILENT = "That session does not show which repository it was about"


@pytest.mark.parametrize(("found", "otherwise", "where", "how"), [
    (Where(A, None, ((A, 3), (B, 1)), 5), None, A,
     f"{UNKNOWN} 5 times, 3 of them in {A}, so I looked in {A}. The others: 1 in {B}."),
    (Where(A, None, ((A, 3),), 3), B, A, f"{UNKNOWN} 3 times, 3 of them in {A}, so I looked in {A}."),
    (Where(A, None, ((A, 3),), 3, (Path("/code/w"),)), None, A,
     f"{UNKNOWN} 3 times, 3 of them in {A} or its worktrees, so I looked in {A}."),
    (Where(A, B), None, A, f"It was started in {B}, a worktree of {A}, so I looked in {A}."),
    (Where(None, None, ((A, 2), (B, 2)), 9), None, None,
     f"{SILENT} (it opened something 9 times: 2 in {A}; 2 in {B}), so I did not look. Start me with --default-repo."),
    (Where(None, None, tuple((Path(f"/code/{n}"), 1) for n in "abcde"), 5), B, B,
     f"{SILENT} (it opened something 5 times: 1 in /code/a; 1 in /code/b; 1 in /code/c; 1 in /code/d)"
     f", so I looked in {B}."),
    (Where(None), None, None, f"{SILENT}, so I did not look. Start me with --default-repo."),
    (None, B, B, f"I looked in {B}."),
    (None, None, None, "I was not told which repository to look in, so I did not look. Start me with --default-repo."),
])  # fmt: skip
def test_WH_4_how_it_was_found_in_whole_sentences(look, monkeypatch, found, otherwise, where, how):
    monkeypatch.setattr(look_module, "worked_in", lambda old: found)
    monkeypatch.setattr(look_module, "_only_there", lambda repo, worktrees: "")
    old = found and Session("old", "t", "/code", NOW, NOW, (), "old.jsonl")
    assert look(otherwise=otherwise)._where(old) == (where, how)
    assert look(otherwise=otherwise, repo=A)._where(old) == (A, f"I looked in {A}.")


def test_WH_2_not_knowing_costs_nothing_more(look, code, worked, play):
    answers(play)
    worked(code)
    found = look()("kiosk QX-77 again?", None)
    assert found.report is None and "does not show which repository" in found.aside
    assert len(play.runs) == 1  # the one that found the session


def test_WH_2_a_folder_that_is_no_repository_is_said_before_anything_else(look, code, worked, play, desk, capsys):
    answers(play)
    worked(code)
    found = look(repo=code)("kiosk QX-77 again?", None)
    assert found.report is None and f"{code} is not a git repository with a commit, so I did not look" in found.aside
    found = look(otherwise=code)("kiosk QX-77 again?", "old")
    assert found.report is None and "is not a git repository" in found.aside
    assert play.runs == []
    assert main(["check", "kiosk?", "--repo", str(code), "--root", str(desk.root)]) == 2
    assert "is not a git repository" in capsys.readouterr().out


def test_WH_3_the_index_remembers_when_the_file_is_gone(home, desk, code, shop, worked):
    path = worked(code, {"file_path": f"{shop.root}/app.py"})
    update(home, desk.root)
    path.unlink()
    assert worked_in(stored(home / "index.db", "old")).repo == shop.root


def test_WH_3_an_index_from_before_is_filled_in_and_loses_nothing(home, desk, code, shop, worked):
    worked(code, {"file_path": f"{shop.root}/app.py"}, name="here")
    gone = worked(code, {"file_path": f"{shop.root}/app.py"}, name="gone")
    update(home, desk.root)
    gone.unlink()
    db = sqlite3.connect(home / "index.db")
    with db:
        db.execute("DROP TABLE places")
    db.close()
    assert stored(home / "index.db", "here").places == ()
    assert update(home, desk.root).read == 1
    assert update(home, desk.root).read == 0
    assert worked_in(stored(home / "index.db", "here")).repo == shop.root
    assert stored(home / "index.db", "gone").turns[1].text == QUOTE


def test_WH_3_what_an_older_version_read_beside_this_one_is_read_again(home, desk, code, shop, worked):
    worked(code, {"file_path": f"{shop.root}/app.py"})
    update(home, desk.root)
    with sqlite3.connect(home / "index.db") as db:  # the background service still has its old code
        db.execute("DELETE FROM places")
    assert (update(home, desk.root).read, update(home, desk.root).read) == (1, 0)
    assert worked_in(stored(home / "index.db", "old")).repo == shop.root


def test_WH_3_what_backread_asked_by_itself_is_no_past_session(home, desk):
    desk.session("mine", NOW - timedelta(days=2), ("user", "kiosk QX-77"), ("assistant", QUOTE), cwd=str(home / "work"))
    desk.session("near", NOW - timedelta(days=2), ("user", "kiosk QX-77"), ("assistant", QUOTE), cwd=f"{home}-old")
    update(home, desk.root)
    assert stored(home / "index.db", "mine") is None and stored(home / "index.db", "near").id == "near"


def test_WH_3_of_two_files_with_one_session_the_longer_stays(home, desk, worked, code):
    longer = worked(code, {"path": "x"}, said="It was the cable after all.")
    desk.session("a-copy", NOW - timedelta(days=3), ("user", "kiosk"), ("assistant", "No idea yet."))
    copy = desk.root / "p" / "a-copy.jsonl"
    for name in ("a-copy", "z-copy"):
        copy.with_name(f"{name}.jsonl").write_text(
            copy.read_text().replace('"sessionId": "a-copy"', '"sessionId": "old"')
        )
    update(home, desk.root)
    assert longer.exists() and stored(home / "index.db", "old").turns[1].text == "It was the cable after all."


@pytest.fixture
def flow(home, look, code, shop, worked, play, server):
    answers(play)
    worked(code, {"file_path": f"{shop.root}/app.py"})
    return look


def test_WH_4_the_owner_sees_what_the_draft_came_from(flow, tmp_path, play, bot, server, shop):
    one = bot(play.claude)
    one.flow.look = flow()
    one.handle("events_api", mention("<@B1> kiosk QX-77 again?"))
    one.flow.work()
    draft = one.flow.store.draft(one.flow.draft_id("Ev1"))
    day = f"{NOW.astimezone():%Y-%m-%d}"
    for text in (full_view(draft), json.dumps(server.to_owner()[-1])):
        assert "the past session" in text and "kiosk QX-77" in text and day in text
        assert "changed since: It tries only once" in text
        assert str(shop.root) in text
    edited = one.flow.edit(draft.id, draft.digest, "U1", "It tries five times.")[1]
    assert full_view(edited).startswith("It tries five times.") and edited.note == draft.note
    assert "past session" not in draft.text and "changed since" not in draft.text and str(shop.root) not in draft.text


def test_WH_4_the_title_is_masked(look, shop, worked, play, desk):
    secret = "hunter" + "2222"
    answers(play)
    path = worked(shop.root)
    path.write_text(path.read_text().replace("kiosk QX-77", f"kiosk QX-77 password={secret}"))
    aside = look()("kiosk QX-77 again?", "old").aside
    assert "kiosk QX-77 password=" in aside and secret not in aside


@pytest.fixture
def refused(bot, server):
    """A reply the owner approved, which Slack does not take."""
    one = bot(says(("The index is there now.", ["F1"])))
    one.handle("events_api", mention())
    one.flow.work()
    one.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    server.mode = "error"
    return one


def told(server) -> list[str]:
    return [m for m in map(json.dumps, server.to_owner()) if "did not go out" in m]


def test_WH_5_a_refused_reply_is_told_once(refused, server, monkeypatch):
    def die(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as killed:  # before the owner heard of it
        killed.setattr(refused.flow.channel, "tell", die)
        with pytest.raises(KeyboardInterrupt):
            refused.flow.deliver()
    refused.flow.deliver()
    refused.flow.deliver()
    [one] = told(server)
    assert "is_archived" in one and "why is the locker page slow?" in one
    assert refused.flow.store.outbox(Sending.REFUSED)


def test_WH_5_once_refused_it_is_never_sent_after_all(refused, server, monkeypatch):
    """Nobody knows whether the owner heard it, and by now Slack would take the reply."""
    tell = refused.flow.channel.tell

    def cut(event, text):
        tell(event, text)
        raise TimeoutError

    with monkeypatch.context() as slow:
        slow.setattr(refused.flow.channel, "tell", cut)
        with pytest.raises(TimeoutError):
            refused.flow.deliver()
    server.mode = "ok"
    before = len(server.messages)
    refused.flow.deliver()
    assert len(server.messages) == before and len(told(server)) == 2


def test_WH_5_one_that_cannot_be_settled_does_not_hold_up_the_next(bot, server, monkeypatch):
    one = bot(says(("The index is there now.", ["F1"])))
    for event in ("Ev1", "Ev2"):
        one.handle("events_api", mention(event_id=event))
        one.flow.work()
        one.handle("interactive", press("send", buttons(server.to_owner()[-1])["send"]))
    [first, _] = one.flow.store.outbox(Sending.PENDING)
    one.flow.store.mark(first.key, Sending.PENDING, Sending.SENDING)  # killed while sending, and then thrown out

    def no(*_):
        raise PermissionError("not_in_channel")

    monkeypatch.setattr(one.flow.channel, "find", no)
    with pytest.raises(PermissionError):
        one.flow.deliver()
    assert [out.key for out in one.flow.store.outbox(Sending.SENDING)] == [first.key]
    assert len(one.flow.store.outbox(Sending.SENT)) == 1
