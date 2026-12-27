"""What the advice in a draft would touch: changes/022, specs/what-it-touches."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from approval_tools import says

from backread import touches
from backread.advice import advises
from backread.check import Evidence, Finding
from backread.draft import write_draft
from backread.investigate import Report, Start
from backread.probes import Refused, run
from backread.redact import MASK
from backread.touches import warning

EVALS = Path(__file__).parents[2] / "evals"
HEAD = "The draft tells somebody to change something."
LOOK = f"{HEAD} Look at this before you send it:"
FOOT = "Something can depend on it without a name."
KEY = "AKIA" + "Q3EGR7TZ5WXN2BKD"


def sentences(name: str) -> list[tuple[str, str]]:
    lines = (EVALS / name).read_text(encoding="utf-8").splitlines()
    return [tuple(line.split("\t", 1)) for line in lines]


@pytest.mark.parametrize(("kind", "text"), sentences("advice-tuned.txt"))
def test_WT_1_the_sentences_the_rules_were_made_with(kind, text):
    assert advises(text) == (kind == "advice")


@pytest.mark.parametrize(
    "text",
    [
        "Please delete it.", "I suggest removing it.", "I would suggest that you drop them.", "Set MAX to 5.",
        "To change the limit, edit `retry.py`.", "Both old notes can go.", "You can clean up the two old files.",
        "It would be cleaner to merge them.", "Once that is in, delete `old.py`.",
        "It is a good candidate for removal.",
        "After that, the folder can be removed.", "There is no need to keep it.", "Then just move it.",
        "建议删掉。", "要改默认值，得改 config.yaml。", "顺手把旧的两份清理掉。", "删掉 `a.md` 和 `b.md` 就行。",
        "旧的那份该删了。",
        "那份可以不要了。", "没必要留着。", "删了重新建一个。",
    ],
)  # fmt: skip
def test_WT_1_advice_in_other_words(text):
    assert advises(text)


@pytest.mark.parametrize(
    "text",
    [
        "The job deletes old rows every night.", "It was removed in March.", "Rows are never deleted.",
        "You must not delete the lock file.", "Don't remove the index, the page needs it.", "It retries 5 times.",
        "Change 021 lists files by name.", "Clean builds take 9 minutes.", "Point releases come out on Mondays.",
        "Split files are joined again when read.", "The step moves files, cleans caches and drops tables.",
        "It should never be renamed.", "The limit is 5 now, it was 3 before.", "",
        "不要删这个文件。", "不建议删。", "这个目录不能删。", "它先删旧文件，再写新的。",
        "脚本先清空目录，然后重建索引。",
        "四月加了索引，现在很快。", "这张表已经删了。", "旧数据会被自动清理。",
    ],
)  # fmt: skip
def test_WT_1_a_plain_fact_is_no_advice(text):
    assert not advises(text)


@pytest.mark.parametrize(
    "piece", [", and ", "you can ", "should be ", "可以", "把", "改 ", "要改 a", "，把删", "`", "a/", "a_", "a.b"]
)
def test_WT_1_a_strange_line_does_not_take_long(piece, books):
    began = time.monotonic()
    advises(piece * 4000)
    warning([f"Delete {piece * 1000}"], *books)
    assert time.monotonic() - began < 3  # one second here; machines that test for others are slower


@pytest.fixture
def books(shop, ledger):
    """Where to look, at which commit, and what the check looked at: two lines of the flour book."""
    commit = shop.commit(
        "Books",
        **{
            "supply/flour/BOOK.md": "# Flour\n" + "row\n" * 20,
            "supply/salt/BOOK.md": "Rows stay.\n",
            "notes/old/first.md": "one\n",
            "notes/old/second.md": "two\n",
            "tools/check.py": "from app.store import load_orders\nNEEDED = ['notes/old/first.md', 'flour/BOOK.md']\n",
            "app/store.py": "def load_orders():\n    return 1\n",
            "docs/index.md": "Every BOOK.md has rows. See first.md and app/stores.\n",
            "Makefile": "all:\n\ttrue\n",
        },
    )
    repo = shop.open()
    args = {"path": "supply/flour/BOOK.md", "last": 2}
    ledger.add("read_file", args, commit, run(repo, "read_file", args))
    return str(shop.root), commit, ledger.entries()


def rows(said: str) -> list[str]:
    head, *found, foot = said.split("\n")
    assert (head, foot) == (LOOK, FOOT)
    return [row.removeprefix("   ") for row in found]


FLOUR = "supply/flour/BOOK.md: 21 lines, the check opened 2 of them; its name is also in tools/check.py:2"


@pytest.mark.parametrize(
    "named",
    [
        "`supply/flour/BOOK.md`",
        "supply/flour/BOOK.md",
        "flour/BOOK.md:3",
        "`./supply/flour/BOOK.md:3-9`",
        "(flour/BOOK.md)",
    ],
)
def test_WT_2_a_file_however_it_is_written(books, named):
    assert rows(warning([f"You can delete {named}."], *books)) == [FLOUR]


def test_WT_2_all_files_of_that_name(books):
    """And "Every BOOK.md" in the index means neither of them."""
    salt = "supply/salt/BOOK.md: 1 line, the check opened none of it; no other file has its name"
    assert rows(warning(["把 BOOK.md 删掉就行。"], *books)) == [FLOUR, salt]


def test_WT_2_more_than_three_of_a_name_are_only_counted(shop, books):
    commit = shop.commit("More", **{f"more/{n}/BOOK.md": "x\n" for n in range(2)})
    folder, _, entries = books
    assert rows(warning(["Delete BOOK.md."], folder, commit, entries)) == ["BOOK.md: 4 files are called that"]


def test_WT_2_an_import_names_it_too(books):
    said = "app/store.py: 2 lines, the check opened none of it; its name is also in tools/check.py:1"
    assert rows(warning(["Remove `app/store.py`."], *books)) == [said]


def test_WT_2_an_import_that_says_which_of_two_it_means(shop, books):
    more = {"web/store.py": "", "a.py": "import store\n", "b.js": "import x from './app/store'\n"}
    commit = shop.commit("Another", **more)
    assert rows(warning(["Remove store.py."], books[0], commit, books[2])) == [
        "app/store.py: 2 lines, the check opened none of it; its name is also in b.js:1, tools/check.py:1",
        "web/store.py: empty; no other file has its name",
    ]


@pytest.mark.parametrize("named", ["notes/old", "`notes/old/`", "`rm -r notes/old`"])
def test_WT_2_a_folder(books, named):
    said = "notes/old/: 2 files, the check opened none of it; its name is also in tools/check.py:2"
    assert rows(warning([f"Then you can remove {named}."], *books)) == [said]


def test_WT_2_a_folder_at_the_top(shop, books):
    """Its name is also a word like any other, so it counts only with a slash."""
    commit = shop.commit("Words", **{"read.md": "The app is fine.\n", "go.sh": "ls app/\n"})
    said = "app/: 1 file, the check opened none of it; its name is also in docs/index.md:1, go.sh:1"
    assert rows(warning(["Move `app/` away."], books[0], commit, books[2])) == [said]


def test_WT_2_the_end_of_a_folders_path(shop, books):
    """As little of the path as somebody would write."""
    paths = ("web/notes/old/x.md", "web/notes/old/deep/y.md", "z/w/notes/a")
    commit = shop.commit("Another", **dict.fromkeys(paths, "x\n"))
    looked = rows(warning(["Delete `web/notes` and `notes/old/deep`."], books[0], commit, books[2]))
    assert [row.split(":")[0] for row in looked] == ["web/notes/", "web/notes/old/deep/"]


def test_WT_2_what_was_opened_is_counted_once(shop, books, ledger):
    repo = shop.open()
    for args in ({"path": "./supply//flour/BOOK.md"}, {"path": "supply/flour/BOOK.md", "first": 2, "last": 9}):
        ledger.add("read_file", args, repo.commit, run(repo, "read_file", args))
    [row] = rows(warning(["Delete flour/BOOK.md."], books[0], books[1], ledger.entries()))
    assert "21 lines, the check opened all of it;" in row
    [row] = rows(warning(["Delete `supply/flour/`."], books[0], books[1], ledger.entries()))
    assert "1 file, the check opened all of it;" in row


@pytest.mark.parametrize("named", ["`load_orders`", "load_orders()", "`load_orders()`"])
def test_WT_2_a_name_in_the_code(books, named):
    said = "`load_orders`: in app/store.py:1, tools/check.py:1"
    assert rows(warning([f"You can remove {named} now."], *books)) == [said]


def test_WT_2_three_places_and_how_many_more(shop, books):
    commit = shop.commit("Uses", **{f"uses/{n}.txt": "\nload_orders\n" for n in range(3)})
    [row] = rows(warning(["Remove `load_orders`."], books[0], commit, books[2]))
    assert row == "`load_orders`: in app/store.py:1, tools/check.py:1, uses/0.txt:2 and 2 more files"
    commit = shop.commit("Fewer", **{"uses/2.txt": None})
    [row] = rows(warning(["Remove `load_orders`."], books[0], commit, books[2]))
    assert row.endswith("uses/0.txt:2 and 1 more file")


def test_WT_2_a_part_of_a_longer_name_is_another_name(shop, books):
    commit = shop.commit("Alike", other_txt="reload_orders load_orders_twice\nold-first.md first.md5\n")
    assert "other" not in warning(["Remove `load_orders` and first.md."], books[0], commit, books[2])


def test_WT_2_signs_in_a_name_are_only_signs(shop, books):
    commit = shop.commit("Signs", **{"a/x+(1)[2].md": "x\n", "b.md": "see x+(1)[2].md\n", "c.md": "see x1.md\n"})
    [row] = rows(warning(["Delete `a/x+(1)[2].md`."], books[0], commit, books[2]))
    assert row.endswith("its name is also in b.md:1")


def test_WT_2_names_from_the_rest_of_the_draft(books):
    said = warning(["The old ones are `first.md` and `second.md`.", "You can delete both."], *books)
    assert [row.split(":")[0] for row in rows(said)] == ["notes/old/first.md", "notes/old/second.md"]
    said = warning(["`first.md` is still used.", "You can delete `second.md`."], *books)
    assert [row.split(":")[0] for row in rows(said)] == ["notes/old/second.md"]


def test_WT_2_a_file_without_an_ending(books):
    said = "Makefile: 2 lines, the check opened none of it; no other file has its name"
    assert rows(warning(["Drop the Makefile."], *books)) == [said]


def test_WT_2_something_that_is_not_text(shop, books):
    (shop.root / "logo.png").write_bytes(b"\0\1\2")
    shop.git("add", "-A")
    shop.git("commit", "-qm", "Logo")
    [row] = rows(warning(["Delete logo.png."], books[0], shop.git("rev-parse", "HEAD"), books[2]))
    assert row == "logo.png: not a text file; no other file has its name"


@pytest.mark.parametrize("text", ["Please delete it.", "Delete `no_such_name`.", "Delete `/`, `.` and `..`."])
def test_WT_3_nothing_known_is_named(books, text):
    assert warning([text], *books) == f"{HEAD} I did not see what, so nobody has looked at what depends on it."


def test_WT_3_no_repository_any_more(books, tmp_path):
    said = f"{HEAD} I could not look at what depends on that."
    assert warning(["Delete it."], str(tmp_path / "gone"), books[1], books[2]) == said


def test_WT_3_a_look_that_takes_too_long(books, monkeypatch):
    def slow(*_, **__):
        raise Refused("that took too long; ask for less")

    monkeypatch.setattr(touches, "lines_with", slow)
    assert warning(["Delete first.md."], *books) == f"{HEAD} I could not look at what depends on that."


def test_WT_3_three_things_are_looked_at(books):
    said = warning(["Delete `first.md`, `second.md`, `Makefile`, `docs/index.md` and `app/store.py`."], *books)
    *looked, more = rows(said)
    assert [row.split(":")[0] for row in looked] == ["notes/old/first.md", "notes/old/second.md", "Makefile"]
    assert more == "and 2 more, not looked at"


def answer(shop, ledger, *facts: str) -> Report:
    args = {"path": "Makefile"}
    entry = ledger.add("read_file", args, shop.open().commit, run(shop.open(), "read_file", args))
    found = tuple(Finding(fact, (Evidence(entry.id, "1| all:\n2| \ttrue"),)) for fact in facts)
    return Report("What now?", shop.open().commit, Start.FRESH, (), found, entries=ledger.entries(), turns=2)


def draft(shop, report, *texts: str):
    ask = says(*((text, ["F1"]) for text in texts))
    now = datetime(2026, 12, 27).astimezone()
    return write_draft(ask, report, draft_id="d", destination={}, repo=str(shop.root), now=now)


def test_WT_4_beside_the_draft_and_not_in_it(books, shop, ledger):
    report = answer(shop, ledger, "One.")
    plain = draft(shop, report, "It is there.", "Two of them are old.")
    advice = draft(shop, report, "It is there.", "You can delete `second.md`.")
    assert plain.note == ""
    assert rows(advice.note)[0].startswith("notes/old/second.md: 1 line,")
    assert "Look at this" not in advice.text and "opened" not in advice.text
    assert advice.digest == replace(advice, note="").digest


def test_WT_4_below_what_was_left_out(books, shop, ledger):
    said = draft(shop, answer(shop, ledger, "One."), "You can delete first.md.", "See https://example.com/x.").note
    first, _, rest = said.partition("\n")
    assert first == "Left out of the draft: 1 sentence with an address that is not in what I looked at."
    assert rows(rest)[0].startswith("notes/old/first.md: ")


def test_WT_4_only_what_is_in_the_draft_counts(books, shop, ledger):
    """The sentence with the advice is left out, so there is nothing to warn of."""
    said = draft(shop, answer(shop, ledger, "One."), "It is there.", "Delete it, see https://example.com/x.").note
    assert "tells somebody" not in said


def test_WT_4_names_cannot_do_anything(shop, books):
    odd = "a\x1b[2K\nb.md"
    commit = shop.commit("Odd", **{f"x/{KEY}/{odd}": "first.md\n", "plain.md": "second.md\n"})
    said = warning(["Delete `first.md`."], books[0], commit, books[2])
    [row] = rows(said)
    assert KEY not in said and "\x1b" not in said and MASK in row


def test_WT_4_the_commit_that_was_checked(shop, books):
    shop.commit("Later", **{"notes/old/first.md": None, "late.md": "second.md\n"})
    assert "1 line" in warning(["Delete `first.md`."], *books)
    assert "late" not in warning(["Delete `second.md`."], *books)
