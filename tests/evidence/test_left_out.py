"""EV-10 to EV-12: a look-up that cannot give everything says what it left out, and where that is."""

from __future__ import annotations

import re

import pytest

from backread import probes
from backread.draft import gone
from backread.probes import MAX_FOLDERS, MAX_LINES, MAX_MATCHES, Refused, run
from backread.store import Draft, Source

ROW = re.compile(r"(\S+?):(\d+)\| ")
PLACE = re.compile(r"^(.+): (\d+) in (\d+) files?$")


def search(shop, pattern: str = "word", **args) -> str:
    return run(shop.open(), "search_code", {"pattern": pattern, **args})


def rows(said: str) -> list[tuple[str, int]]:
    return [(m[1], int(m[2])) for line in said.split("\n") if (m := ROW.match(line))]


def places(said: str) -> dict[str, tuple[int, int]]:
    return {m[1]: (int(m[2]), int(m[3])) for line in said.split("\n") if (m := PLACE.match(line))}


def test_EV_10_a_big_file_does_not_push_the_others_out(shop):
    small = {f"z/{n}.md": "word\nword\n" for n in range(5)}
    shop.commit("start", **{"a.lock": "word\n" * 500, **small})
    said = search(shop)
    shown = rows(said)
    assert len(shown) == MAX_MATCHES and shown == sorted(shown)
    assert [r for r in shown if r[0] == "a.lock"] == [("a.lock", n) for n in range(1, 51)]
    assert {r for r in shown if r[0] != "a.lock"} == {(name, n) for name in small for n in (1, 2)}
    assert said.split("\n")[MAX_MATCHES:] == ["… 450 more matches not shown, all in the files above"]


def test_EV_10_what_is_left_is_told_by_folder(shop):
    files = {f"cards/{n // 50}/{n}.md": "word\n" for n in range(200)}
    files |= {"tools/ledger/a.py": "word\nword\n", "tools/ledger/b.py": "word\n", "zz.txt": "word\n"}
    shop.commit("start", **files, **{"other/none.md": "nothing\n"})
    said = search(shop)
    shown = [name for name, _ in rows(said)]
    assert len(shown) == MAX_MATCHES == len(set(shown)) and shown == sorted(shown)
    # Every place has its turn.
    assert {"tools/ledger/a.py", "tools/ledger/b.py", "zz.txt", "cards/3/150.md"} <= set(shown)
    assert places(said) == {
        "cards/0/": (50, 50), "cards/1/": (50, 50), "cards/2/": (50, 50), "cards/3/": (50, 50),
        "tools/ledger/": (3, 2), "zz.txt": (1, 1),
    }  # fmt: skip
    assert f"\n… {204 - MAX_MATCHES} more matches not shown. All 204 are in:\ncards/0/: 50 in 50 files\n" in said
    assert "\nzz.txt: 1 in 1 file\n" in said
    assert said.endswith("\nGive a folder as glob to see more of what is in it.")
    # And that works.
    assert rows(search(shop, glob="tools/ledger/")) == [
        ("tools/ledger/a.py", 1), ("tools/ledger/a.py", 2), ("tools/ledger/b.py", 1),
    ]  # fmt: skip


def test_EV_10_too_many_folders_are_put_together_and_nothing_is_lost(shop):
    many = {f"notes/{n}/x.md": "word\n" for n in range(MAX_FOLDERS + 20)}
    few = {f"src/{n}/x.py": "word\nword\n" for n in range(5)}
    loose = {f"top{n}.md": "word\n" for n in range(3)}
    shop.commit("start", **many, **few, **loose)
    assert places(search(shop)) == {
        "notes/": (MAX_FOLDERS + 20, MAX_FOLDERS + 20), **{f"src/{n}/": (2, 1) for n in range(5)},
        **{name: (1, 1) for name in loose},  # a few files beside the folders have a name of their own
    }  # fmt: skip


@pytest.mark.parametrize(("beside", "taken_apart"), [(1, True), (2, False)])
def test_EV_10_a_folder_is_taken_apart_when_all_of_it_fits(shop, beside, taken_apart):
    inside = {f"notes/{n}/{m}.md": "word\n" for n in range(MAX_FOLDERS - 1) for m in range(2)}
    shop.commit("start", **inside, **{f"b{n}.md": "word\n" for n in range(beside)})
    found = places(search(shop))
    assert len(found) == (MAX_FOLDERS if taken_apart else 1 + beside)
    assert ("notes/7/" in found) == taken_apart


def test_EV_10_the_fullest_folder_goes_first(shop):
    full = {f"full/{n}/{m}.md": "word\n" for n in range(25) for m in range(3)}
    small = {f"few/{n}/x.md": "word\n" for n in range(25)}
    shop.commit("start", **full, **small)
    found = places(search(shop))
    assert found["few/"] == (25, 25) and found["full/24/"] == (3, 3) and len(found) == 26


def test_EV_10_exactly_as_many_folders_as_fit(shop):
    shop.commit("start", **{f"{n:02}/{m}.md": "word\n" for n in range(MAX_FOLDERS) for m in range(2)})
    assert places(search(shop)) == {f"{n:02}/": (2, 2) for n in range(MAX_FOLDERS)}


def test_EV_10_too_many_folders_at_the_top(shop):
    shop.commit("start", **{f"{n:02}/x.md": "word\n" for n in range(MAX_MATCHES + 1)})
    found = places(search(shop))
    assert len(found) == MAX_FOLDERS and found["22 other places in the top folder"] == (22, 22)


def test_EV_10_files_next_to_folders_are_counted_too(shop):
    beside = {f"a/{n}.md": "word\n" for n in range(70)}
    shop.commit("start", **beside, **{"a/deep/x.md": "word\n"})
    found = places(search(shop))
    assert found == {"a/deep/": (1, 1), "files right in a/": (70, 70)}  # more than a few are counted together
    assert found == places(search(shop, glob="a/"))


def test_EV_10_files_in_the_top_folder(shop):
    shop.commit("start", **{f"{n}.md": "word\n" for n in range(70)}, **{"a/x.md": "word\n"})
    assert places(search(shop)) == {"a/": (1, 1), "files right in the top folder": (70, 70)}


def test_EV_10_more_than_three_files_beside_a_folder_are_counted_together(shop):
    shop.commit("start", **{f"a/{n}.md": "word\n" for n in range(70)}, **{f"{n}.md": "word\n" for n in range(4)})
    assert places(search(shop)) == {"a/": (70, 70), "files right in the top folder": (4, 4)}


def test_EV_10_a_folder_with_too_many_in_it_still_shows_the_fullest(shop):
    many = {f"notes/{n}/{m}.md": "word\n" for n in range(MAX_FOLDERS + 20) for m in range(1 + (n > MAX_FOLDERS + 17))}
    shop.commit("start", **many)
    found = places(search(shop, glob="notes/"))
    assert len(found) == MAX_FOLDERS
    assert found["notes/58/"] == found["notes/59/"] == (2, 2)
    assert found["21 other places in notes/"] == (21, 21)
    assert sum(matches for matches, _ in found.values()) == len(many)


def test_EV_10_as_many_as_fit_are_given_as_before(shop):
    shop.commit("start", **{f"{n:02}.md": "word\n" for n in range(MAX_MATCHES)})
    assert search(shop) == "\n".join(f"{n:02}.md:1| word" for n in range(MAX_MATCHES))


def test_EV_10_a_long_answer_loses_rows_and_not_where_the_rest_is(shop, monkeypatch):
    monkeypatch.setattr(probes, "MAX_CHARS", 2_000)
    shop.commit("start", **{f"{'ab'[n % 2]}/{n}.md": f"word {'x' * 280}\n" for n in range(80)})
    said = search(shop)
    assert len(said) <= 2_000 + 100
    assert "cut here" in said and places(said) == {"a/": (40, 40), "b/": (40, 40)}
    assert 0 < len(rows(said)) <= 7
    assert said.index("cut here") < said.index("All 80 are in:")
    monkeypatch.setattr(probes, "MAX_CHARS", 10)
    said = search(shop)
    assert not rows(said) and places(said) == {"a/": (40, 40), "b/": (40, 40)}


def test_EV_10_only_the_files_that_are_shown_are_read(shop, monkeypatch):
    shop.commit("start", **{f"{n}.md": "word\n" for n in range(MAX_MATCHES + 40)})
    read, blob = [], probes._blob
    monkeypatch.setattr(probes, "_blob", lambda repo, path: read.append(path) or blob(repo, path))
    search(shop)
    assert len(read) == MAX_MATCHES


def test_EV_11_a_history_that_goes_on_says_so(shop):
    for n in range(52):
        shop.commit(f"change {n}", app_py=f"x = {n}\n")
    repo = shop.open()
    more = "… older commits not shown; limit can be up to 50"
    said = run(repo, "file_history", {"path": "app.py"}).split("\n")
    assert len(said) == 21 and said[-1] == more and said[-2].endswith(" change 32")
    said = run(repo, "file_history", {"path": "app.py", "limit": 500}).split("\n")
    assert len(said) == 51 and said[-1] == "… older commits not shown" and said[-2].endswith(" change 2")


@pytest.mark.parametrize("limit", [3, 4])
def test_EV_11_a_history_that_ends_does_not(shop, limit):
    for n in range(3):
        shop.commit(f"change {n}", app_py=f"x = {n}\n")
    said = run(shop.open(), "file_history", {"path": "app.py", "limit": limit}).split("\n")
    assert len(said) == 3 and said[-1].endswith(" change 0")


def test_EV_12_a_big_folder_in_parts(shop):
    shop.commit("start", **{f"many/{n:04}.md": "x\n" for n in range(1000)})
    repo = shop.open()
    said = run(repo, "read_file", {"path": "many"}).split("\n")
    assert said[0] == "a folder:" and said[1] == "0000.md" and said[MAX_LINES] == "0399.md"
    assert said[MAX_LINES + 1 :] == ["… names 401 to 1000 not shown"]
    said = run(repo, "read_file", {"path": "many", "first": 401, "last": 402}).split("\n")
    assert said == ["a folder:", "0400.md", "0401.md", "… names 403 to 1000 not shown"]
    assert run(repo, "read_file", {"path": "many", "first": 1000}).split("\n") == ["a folder:", "0999.md"]
    with pytest.raises(Refused, match=r"^the folder has 1000 names$"):
        run(repo, "read_file", {"path": "many", "first": 1001})


def test_EV_12_the_rest_of_a_long_file_without_saying_where_it_ends(shop):
    shop.commit("start", app_py="".join(f"line {n}\n" for n in range(1, 1001)))
    repo = shop.open()
    said = run(repo, "read_file", {"path": "app.py", "first": 401}).split("\n")
    assert said[0] == "401| line 401" and said[-1] == "… lines 801 to 1000 not shown" and len(said) == MAX_LINES + 1
    with pytest.raises(Refused, match=r"^the file has 1000 lines$"):
        run(repo, "read_file", {"path": "app.py", "first": 9, "last": 8})


def test_EV_12_a_folder_with_nothing_in_it(shop):
    shop.git("commit", "-q", "--allow-empty", "-m", "nothing yet")
    assert run(shop.open(), "read_file", {"path": "."}) == "a folder:\n"


def rests_on(shop, quote: str, place: str, **args) -> Draft:
    """A draft whose one source is a search."""
    source = Source("search_code", {"pattern": "word", **args}, quote, place)
    return Draft("d", 1, "why?", {}, "text", (source,), str(shop.root), shop.git("rev-parse", "HEAD").strip())


def test_EV_10_a_draft_stays_good_when_only_the_list_has_changed(shop):
    quoted = {"src/z.py": "# the word that counts\n"}
    shop.commit("start", **{f"src/{n:02}.md": "word\n" for n in range(MAX_MATCHES - 1)}, **quoted)
    assert "that counts" in search(shop)
    draft = rests_on(shop, "the word that counts", "src/z.py:1")
    # As many again that come before it, and it is no longer among those that are given.
    shop.commit("more", **{f"src/{n:02}b.md": "word\n" for n in range(MAX_MATCHES)})
    assert "that counts" not in search(shop)
    assert gone(draft) == []
    shop.commit("drop it", **{"src/z.py": "# nothing\n"})
    assert gone(draft) == ["src/z.py:1"]


def test_EV_10_a_quote_with_no_place_of_its_own_is_looked_for_as_before(shop):
    shop.commit("start", **{f"src/{n:02}.md": "word\n" for n in range(MAX_MATCHES + 9)})
    draft = rests_on(shop, "All 69 are in:", "a search for word")
    shop.commit("something else", other_txt="nothing\n")
    assert gone(draft) == []
    shop.commit("one more", other_txt="word\n")
    assert gone(draft) == ["a search for word"]
