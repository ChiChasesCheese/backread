"""What the advice in a draft would touch: changes/022, specs/what-it-touches."""

from __future__ import annotations

import ast
import time
from dataclasses import replace
from pathlib import Path

import pytest
from approval_tools import THREAD, says

from backread import touches
from backread.advice import advises
from backread.check import Evidence, Finding
from backread.flow import Looked
from backread.imports import can_read, family, module, with_imports
from backread.investigate import Report, Start
from backread.probes import Refused, run
from backread.redact import MASK
from backread.touches import FOOT, HEAD, warning, without

EVALS = Path(__file__).parents[2] / "evals"
LOOK = f"{HEAD} Look at this before you send it:"
OTHER = f"{HEAD} That sentence names nothing I know; the draft does in another one. Look at this before you send it:"
NOTHING = f"{HEAD} I did not see what, so nobody has looked at what depends on it."
NOWHERE = "I found its name in no other text file."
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
        "删掉 a.py。", "删除 `a.py`。", "把它删了。", "保留 a.md，删掉 b.md。", "已经没人用了可以删掉。",
        "把 DEBUG 设成 False。",
        "把版本升级到 2.0。", "You'll need to update `x.py`.", "The fix is to delete `a.py`.", "Deleting it is safe.",
        "- Delete `a.py`", "1. Remove the old list.", "It is not used anywhere and can be deleted.",
        "Nobody uses it, so you can delete it.", "没有人用它了，可以删掉。", "如果没人用，就删掉。",
        "旧的那个任务直接干掉就好。", "没用的话删了吧。", "这两个脚本合到一起更清楚。", "拆成两个文件会更好维护。",
        "可以考虑删除 `old.py`。", "考虑把这两张表并成一张。", "这段逻辑值得重写。", "这个参数应当废弃。",
        "先停了这个任务，再看有没有人找。", "旧文件别留着了。", "别再留两份配置了。", "没必要留着了。",
        "换掉旧的那份就行。", "把开关关了。",
        "把 timeout 调大到 30 秒。", "重试次数调小一点比较好。", "建议回滚到上一个版本。", "回滚这个提交吧。",
        "把这段抽成一个函数。",
        "这几个常量可以挪到 `config.py`。", "把脚本迁到 `tools/` 下面。", "最好重构一下这个模块。",
        "那张表该退役了。",
        "可以把第二份剔除。", "建议弃用旧接口。", "把默认值恢复成 5。", "这一行注释掉就好了。",
        "要解决的话，把缓存清一下。",
        "想省空间的话，日志可以裁掉一半。", "旧索引可以丢弃。", "不如把两边统一成小写。", "这里得修一下。",
        "顺便把拼写改对。",
        "那份副本删除即可。", "名字改短一点更好。", "先备份，再把旧表清空。", "如果确认没人用，可以把它下线。",
        "等任务跑完，再删掉旧的。",
        "确认不会报错，再删掉旧文件。", "这个目录整个搬走吧。",
        "旧的已经可以删掉了。", "现在已经可以把它删掉了。",
        "旧的会报错，删掉就行。", "它每次都报错，可以删掉。",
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
        "不应该删。", "不应该改名。", "不需要更新。", "不需要改配置。", "是否应该删除，我没查到。",
        "不确定是不是可以删掉。",
        "它把价格改成整数。", "脚本把旧文件移到 `old/`。", "如果把它删掉，任务会失败。", "删除操作是异步的。",
        "It is not safe to delete it.", "This isn't safe to remove.", "It is not worth removing.",
        "It can't be deleted.",
        "Neither file can be deleted.", "None of these can be removed.", "Nothing should be deleted.",
        "I don't know if it can be deleted.", "Delete is a soft delete.", "Rebuild time is 4 minutes.",
        "Rename is not supported.", "The API has four calls: create, read, update, delete.",
        "脚本每天自动更新这个列表就行。", "定时任务会清空目录，再重新生成。", "它会把旧的删掉，再写新的。",
        "升级的时候会先停掉旧的服务，再换成新的。",
        "这个命令默认删掉三天前的文件，再重建索引。", "上个月已经把配置改成 `a.yaml` 了。",
        "发布脚本会自动把版本升到 2.0，再重新打包。",
        "那次提交只把名字改成了小写。", "系统会在凌晨清理日志，这样磁盘会更干净。",
        "它从不删除原文件，只把副本移走。", "重跑时会直接覆盖旧的结果。",
        "程序启动时会先清空缓存，再重新加载。", "这一步会先删掉旧表，然后重建。",
        "迁移脚本已经把两份合并成一份就好。", "每次部署会直接替换整个目录。",
        "旧的那份会被直接删掉。", "它会顺手把临时文件删掉。", "之前的同事直接删掉了那份文件。",
        "缓存满了会自动清掉旧的就行。",
        "四月的提交把重试次数从 3 调到了 5。", "这个函数把两张表合成一张再返回。", "回滚用的是上一个版本的镜像。",
        "重构是在 6 月做的。",
        "迁移分三步跑，每步约 4 分钟。", "弃用的接口还在返回数据。", "它把大写改成小写，然后去掉空格。",
        "旧表在 v3 里退役了。",
        "没有人动过这份配置。", "第二份是从第一份复制来的，内容一样。", "这个开关默认是关的。",
        "清理任务每周日跑一次。", "丢弃的消息会记到日志里。",
        "提交说明写的是「删掉旧的价格表」。", "删除要两个人批准。", "没查到谁删的。", "合并以后只剩一张表。",
        "这两份的内容不一样，不能合并。",
        "它改名是因为和标准库重名。", "上次有人想删掉它，后来没删。", "代码里写着：先备份，再清空。",
        "合并以后更清楚。", "改成异步以后更稳。",
        "上次重构让代码更清楚。", "不用留意大小写。", "拆成两个文件以后更好维护。", "这个 bug 在上个版本修掉了。",
        "搬运脚本在 tools 里。", "恢复到昨天的数据要 2 小时。", "调大以后内存会多占一倍。", "改长了会被截断。",
        "考虑到兼容，旧接口还留着。", "他们考虑过把它删掉，没删。", "留着它是因为审计要用。",
        "现在的做法是每次重写整份文件。",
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
    warning(f"Delete {piece * 1000}", *books)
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


@pytest.fixture
def look(shop, books):
    """Add files, and say what a sentence would touch then."""

    def one(text: str, entries=books[2], **files: str | None) -> list[str]:
        commit = shop.commit("More", **files) if files else books[1]
        return rows(warning(text, books[0], commit, entries))

    return one


def rows(said: str) -> list[str]:
    head, *found, foot = said.split("\n")
    assert head in (LOOK, OTHER) and foot == FOOT
    return [row.removeprefix("   ") for row in found]


def names(found: list[str]) -> list[str]:
    return [row.split(": ")[0] for row in found]


FLOUR = (
    "supply/flour/BOOK.md: 21 lines, the check saw 2 of them. I found its name in tools/check.py:2. "
    "It may also be meant in docs/index.md:1."
)


@pytest.mark.parametrize(
    "named",
    [
        "`supply/flour/BOOK.md`",
        "supply/flour/BOOK.md",
        "flour/BOOK.md:3",
        "`./supply/flour/BOOK.md:3-9`",
        "(flour/BOOK.md)",
        "`/supply/flour/BOOK.md#L3-L9`",
        "**supply/flour/BOOK.md**",
        "“flour/BOOK.md”",
    ],
)
def test_WT_2_a_file_however_it_is_written(look, named):
    assert look(f"You can delete {named}.") == [FLOUR]


@pytest.mark.parametrize(
    "text", ["可以删掉flour/BOOK.md。", "把flour/BOOK.md删掉就行。", "建议删掉`flour/BOOK.md`这一份。"]
)
def test_WT_2_a_file_between_chinese_words(look, text):
    assert look(text) == [FLOUR]


def test_WT_2_a_name_in_chinese(look):
    files = {"docs/说明.md": "x\n", "docs/read.md": "见 说明.md\n"}
    assert names(look("可以删掉 docs/说明.md。", **files)) == ["docs/说明.md"]
    assert "I found its name in docs/read.md:1." in look("删掉`说明.md`。", **{"z": "z\n"})[0]
    assert names(look("可以删掉说明.md，没人用。", **{"y": "y\n"})) == ["docs/说明.md"]


def test_WT_2_a_name_with_spaces(look):
    files = {"docs/My Notes.md": "x\n", "ops/Notes.md": "y\n", "z.md": "My Notes.md\n"}
    for text in ("You can delete `docs/My Notes.md`.", "You can delete docs/My Notes.md.", "Delete My Notes.md."):
        [row] = look(text, **files | {"n": f"{len(text)}\n"})
        assert row.startswith("docs/My Notes.md: 1 line,") and "I found its name in z.md:1." in row


def test_WT_2_all_files_of_that_name(look):
    """The index says "Every BOOK.md", which names neither for certain. "flour/BOOK.md" is not the one for salt."""
    salt = "supply/salt/BOOK.md: 1 line, the check saw none of it. "
    salt += "Nothing names it for certain, but `BOOK.md` may mean it in docs/index.md:1."
    assert look("把 BOOK.md 删掉就行。") == [FLOUR, salt]


def test_WT_2_one_at_the_top_and_one_below(look):
    files = {"config.py": "A = 1\n", "app/config.py": "B = 1\n", "read.md": "The server reads app/config.py.\n"}
    top, below = look("You can delete `config.py`.", **files)
    assert top == f"config.py: 1 line, the check saw none of it. {NOWHERE}"
    assert below == "app/config.py: 1 line, the check saw none of it. I found its name in read.md:1."
    [row] = look("You can delete `./app/config.py`.", **{"other": "x\n"})
    assert row.startswith("app/config.py: ")


@pytest.mark.parametrize("line", ["config.py", "see ./config.py.", "../config.py", "`config.py`", "open('config.py')"])
def test_WT_2_the_one_at_the_top_is_named_without_a_folder(look, line):
    """There are two, so a bare name may mean either, but one with another folder in front does not."""
    top, below = look("Delete config.py.", **{"config.py": "", "app/config.py": "", "a/read.md": f"{line}\n"})
    assert top == "config.py: empty. I found its name in a/read.md:1."
    assert "a/read.md:1" in top and "may mean it in a/read.md:1" in below


def test_WT_2_more_than_three_of_a_name_are_only_counted(look):
    more = {f"more/{n}/BOOK.md": "x\n" for n in range(2)}
    assert look("Delete BOOK.md.", **{"more/0/BOOK.md": "x\n"}) != ["BOOK.md: 3 files are called that"]
    assert look("Delete BOOK.md.", **more | {"more/1/x": ""}) == ["BOOK.md: 4 files are called that"]
    deep = {f"more/{n}/old/x": "x\n" for n in range(4)}
    assert look("Delete `old/`.", **deep) == ["old/: 5 folders are called that"]


STORE = "app/store.py: 2 lines, the check saw none of them. "


@pytest.mark.parametrize(
    ("where", "line"),
    [
        ("tools/check.py", "from app.store import load_orders"),
        ("tools/check.py", "import os, app.store as s  # x"),
        ("tools/check.py", "    from app import other, store"),
        ("tools/check.py", "from app import (other, store)"),
        ("tools/check.py", "python -m app.store"),
        ("tools/check.py", "open('app/store.py')"),
        ("app/cart.py", "from .store import x"),
        ("app/cart.py", "from . import store as s"),
        ("app/deep/cart.py", "from ..store import x"),
        ("app/deep/er/cart.py", "from ... import store"),
        ("web/page.vue", "import x from '../app/store'"),
    ],
)
def test_WT_2_what_loads_it_names_it(look, where, line):
    [row] = look("Remove `app/store.py`.", **{"tools/check.py": "", where: f"{line}\n"})
    assert row == f"{STORE}I found its name in {where}:1."


@pytest.mark.parametrize(
    "begin", ["from app import (", "from app import (  # noqa", "from app import (a, b,", "from  app import ( a,"]
)
def test_WT_2_names_on_the_lines_below(look, begin):
    more = {"tools/check.py": f"{begin}\n    restore,\n    store,  # this one\n    third)\nstore = 1\n"}
    [row] = look("Remove `app/store.py`.", **more)
    assert row == f"{STORE}I found its name in tools/check.py:3."


@pytest.mark.parametrize(
    ("where", "line"),
    [
        ("tools/check.py", "from .store import x"),
        ("tools/check.py", "from . import store"),
        ("app/deep/cart.py", "from .store import x"),
        ("tools/check.py", "from web import store"),
        ("tools/check.py", "from web import (\n    store,\n)"),
        ("tools/check.py", "from app import (\n    a,\n)\n" + "\n" * 80 + "store,"),
        ("tools/check.py", "from app import (a)\nstore,"),
        ("tools/check.py", "store = random.store(1)  # from the store"),
        ("tools/check.py", "from store_front import app"),
        ("read.md", "Take it from the store, or use a store. import store"),
        ("page.js", "import x from './store'; import store from 'x'"),
        ("main.go", 'import "store"'),
    ],
)
def test_WT_2_the_same_word_for_something_else(look, where, line):
    """Another folder's file of that name, a thing out of a module, a variable, a text, another language."""
    [row] = look("Remove `app/store.py`.", **{"tools/check.py": "", where: f"{line}\n"})
    assert row == f"{STORE}{NOWHERE}"


@pytest.mark.parametrize("line", ["import store", "import os, store", "from store import x", "from store import (a,"])
def test_WT_2_an_import_that_does_not_say_which_folder(look, line):
    [row] = look("Remove `app/store.py`.", **{"tools/check.py": f"{line}\n"})
    assert row == f"{STORE}Nothing names it for certain, but `store` may mean it in tools/check.py:1."
    [top, below] = look("Remove `store.py`.", **{"store.py": ""})
    assert top == "store.py: empty. I found its name in tools/check.py:1."
    assert below == f"{STORE}Nothing names it for certain, but `store` may mean it in tools/check.py:1."


def test_WT_2_an_import_that_says_which_of_two_it_means(look):
    more = {
        "web/store.py": "",
        "a.py": "import store\n",
        "b.py": "import web.store\n",
        "c.py": "from web import store\n",
    }
    app, web = look("Remove store.py.", **more)
    assert app.endswith("I found its name in tools/check.py:1. It may also be meant in a.py:1.")
    assert web == "web/store.py: empty. I found its name in b.py:1, c.py:1. It may also be meant in a.py:1."


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("import c from './cart'", "I found its name in src/page.ts:1."),
        ('import { a } from "./cart/index.js"', "I found its name in src/page.ts:1."),
        ("const c = require('./cart/index')", "I found its name in src/page.ts:1."),
        ("jest.mock('../src/cart')", "I found its name in src/page.ts:1."),
        ("export * from 'src/cart'", "I found its name in src/page.ts:1."),
        ("import c from '@/cart'", "Nothing names it for certain, but `cart` may mean it in src/page.ts:1."),
        ("import c from '../cart'", NOWHERE),
        ("const cart = './basket' // cart", NOWHERE),
    ],
)
def test_WT_2_a_file_that_goes_by_the_name_of_its_folder(look, line, said):
    [row] = look("Delete `src/cart/index.ts`.", **{"src/cart/index.ts": "1\n", "src/page.ts": f"{line}\n"})
    assert row == f"src/cart/index.ts: 1 line, the check saw none of it. {said}"


def test_WT_2_only_some_names_stand_for_a_folder(shop, books):
    files = {"pay/__init__.py": "", "pay/index.py": "", "a.py": "import pay.index\n", "b.py": "from pay import x\n"}
    (shop.root / "pay").mkdir()
    for name, text in files.items():
        (shop.root / name).write_text(text)
    commit = shop.commit("Pay")
    first, second = rows(warning("Delete `pay/__init__.py` and `pay/index.py`.", books[0], commit, books[2]))
    assert first == "pay/__init__.py: empty. I found its name in a.py:1, b.py:1."  # what is inside loads it as well
    assert second == "pay/index.py: empty. I found its name in a.py:1."


@pytest.mark.parametrize(
    ("name", "where", "line", "perhaps"),
    [
        ("src/store.rs", "src/main.rs", "mod store;", True),
        ("src/store.rs", "src/main.rs", "let store = 1;", False),
        ("src/store.rs", "src/main.go", 'import "store"', False),
        ("lib/store.rb", "lib/a.rb", "require_relative 'store'", True),
        ("lib/store.rb", "lib/a.rb", "require_relative 'restore'", False),
    ],
)
def test_WT_2_code_whose_imports_are_not_read(look, name, where, line, perhaps):
    """There is only the word, on a line that loads something."""
    [row] = look(f"Delete `{name}`.", **{name: "x\n", where: f"{line}\n"})
    maybe = f"Nothing names it for certain, but `store` may mean it in {where}:1."
    assert row == f"{name}: 1 line, the check saw none of it. {maybe if perhaps else NOWHERE}"


def loaded(path: str, *lines: str) -> list[str]:
    rows = [(path, number, line) for number, line in enumerate(lines, 1)]
    return [one if from_top else f"~{one}" for *_, loads in with_imports(rows) for one, from_top in loads]


@pytest.mark.parametrize(
    ("path", "lines", "said"),
    [
        ("a/b/c.py", ["from ..x.y import (z)"], ["a/x/y", "a/x/y/z"]),
        ("a/c.py", ["import os.path as p, x.y  # and not, z"], ["~os/path", "~x/y"]),
        ("a/c.py", ["from x import y, z as w  # and not, v"], ["~x", "~x/y", "~x/z"]),
        ("a/c.py", ["x = 'from y import z'"], []),
        ("a/c.py", ["from x import (  # a)", "    y,", "    z)"], ["~x", "~x", "~x/y", "~x", "~x/z"]),
        ("a/c.py", ["from x import (y)", "z"], ["~x", "~x/y"]),
        ("a/c.py", ["from x import (", "y = z"], ["~x"]),
        ("a/c.ts", ["import x from './x.js'; import('../y')"], ["a/x", "y"]),
        ("a/c.ts", ["import x from '~/x'; import y from 'y/index'"], ["~x", "~y"]),
        ("a/c.ts", ["import x from '.'; import '..'"], ["a", "."]),
        ("a/c.scss", ["@use './x'; @import \"y/z.css\";"], ["a/x", "~y/z"]),
    ],
)
def test_WT_2_what_a_line_loads(path, lines, said):
    assert loaded(path, *lines) == said


@pytest.mark.parametrize(("path", "number", "said"), [("a.py", 61, 2), ("a.py", 62, 0), ("b.py", 2, 0)])
def test_WT_2_names_below_are_not_far_below_and_in_the_same_file(path, number, said):
    """Only the lines with a name in them are seen, so nobody sees where the list ends."""
    [_, (*_, loads)] = with_imports([("a.py", 1, "from x import ("), (path, number, "y")])
    assert len(loads) == said


@pytest.mark.parametrize(
    ("one", "other"),
    [
        one.split()
        for one in (
            "py pyi", "js vue", "mjs cjs", "jsx tsx", "ts svelte", "css less", "scss sass", "h cpp", "hpp cc", "c h",
            "java kt", "sh zsh", "bash sh", "rb rb", "go go", "rs rs", "php php", "swift swift",
        )
    ],
)  # fmt: skip
def test_WT_2_kinds_of_code(one, other):
    assert family(f"a.{one}") is family(f"b/c.d.{other}") is not None
    assert can_read(f"a.{one}") == (one in ["py", "js", "mjs", "jsx", "ts", "css", "scss"])
    others = [kind for kind in ("py", "js", "css", "h", "java", "sh", "rb", "go", "rs", "php", "swift") if kind != one]
    assert sum(family(f"a.{one}") is family(f"a.{kind}") for kind in others) <= 1


@pytest.mark.parametrize("name", ["py", ".py", "a.py/README", "a.md", "a.pyc", "a"])
def test_WT_2_no_code(name):
    assert family(name) is None and not can_read(name)


@pytest.mark.parametrize(
    ("path", "said"),
    [
        ("a/__init__.py", "a"), ("a/__init__.pyi", "a"), ("a/mod.rs", "a"), ("a/index.ts", "a"), ("a/index.css", "a"),
        ("a/index.py", "a/index"), ("a/main.py", "a/main"), ("index.ts", "index"), ("a/index.c", "a/index"),
        ("a/x.json", "a/x.json"), ("a/index", "a"), ("a.b/x.d.ts", "a.b/x.d"),
    ],
)  # fmt: skip
def test_WT_2_what_a_file_is_called_when_it_is_loaded(path, said):
    assert "/".join(module(path)) == said


def test_WT_2_pythons_own_parser_says_the_same():
    """For all the code of Backread. The names in strings that hold code count too, and there are a few."""
    root = Path(touches.__file__).parents[2]
    files = [*root.glob("src/**/*.py"), *root.glob("tests/**/*.py")]
    many, more = 0, 0
    for file in files:
        path, text = str(file.relative_to(root)), file.read_text(encoding="utf-8")
        said = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                said |= {(one.name.replace(".", "/"), False) for one in node.names}
            elif isinstance(node, ast.ImportFrom):
                above = Path(path).parents[node.level - 1] if node.level else Path()
                base = above / (node.module or "").replace(".", "/")
                said |= {(str(base), node.level > 0), *((str(base / one.name), node.level > 0) for one in node.names)}
        rows = ((path, number, line) for number, line in enumerate(text.split("\n"), 1))
        found = {one for *_, loads in with_imports(rows) for one in loads}
        assert said <= found, path
        many, more = many + len(said), more + len(found - said)
    assert many > 1500 and more < 60


def test_WT_2_code_comes_before_text(look):
    [row] = look("Delete first.md.", **{f"a/{n}.md": "first.md\n" for n in range(4)})
    assert "I found its name in tools/check.py:2, a/0.md:1, a/1.md:1 and 3 more files." in row


@pytest.mark.parametrize("named", ["notes/old", "`notes/old/`", "`rm -r notes/old`", "`old`", "old/"])
def test_WT_2_a_folder(look, named):
    said = "notes/old/: 2 files, the check looked into none of them. I found its name in tools/check.py:2."
    assert look(f"Then you can remove {named}.") == [said]


def test_WT_2_a_folder_at_the_top(look):
    """Its name is also a word like any other, so it counts only with a slash, or in an import."""
    files = {"read.md": "The app is fine.\n", "go.sh": "ls app/\n", "b.py": "import app\n", "z/app/x": "in z/app/\n"}
    row, other = look("Move `app/` away.", **files)
    assert "I found its name in b.py:1, go.sh:1, tools/check.py:1 and 1 more file." in row
    assert other.startswith(
        "z/app/: 1 file, the check looked into none of it. Nothing names it for certain, but `app` "
    )
    assert other.endswith(" may mean it in b.py:1, tools/check.py:1.")


def test_WT_2_the_end_of_a_folders_path(look):
    """As little of the path as somebody would write."""
    paths = ("web/notes/old/x.md", "web/notes/old/deep/y.md", "z/w/notes/a")
    found = look("Delete `web/notes` and `notes/old/deep`.", **dict.fromkeys(paths, "x\n"))
    assert names(found) == ["web/notes/", "web/notes/old/deep/"]


def test_WT_2_an_ordinary_word_is_no_folder(look):
    files = {"Tests/a.swift": "x\n", "old.swift": "y\n"}
    assert names(look("Tests pass, so you can delete `old.swift`.", **files)) == ["old.swift"]


def test_WT_2_what_was_seen_is_counted_once(shop, look, ledger):
    repo = shop.open()
    looked = [
        ("read_file", {"path": "./supply//flour/BOOK.md", "last": 9}),
        ("read_file", {"path": "supply/flour/BOOK.md", "first": 5, "last": 12}),
        ("search_code", {"pattern": "row", "glob": "supply/flour/*"}),
        ("search_code", {"pattern": "Rows"}),
    ]
    saw = []
    for probe, args in looked:
        ledger.add(probe, args, repo.commit, run(repo, probe, args))
        [row] = look("Delete flour/BOOK.md.", entries=ledger.entries())
        saw.append(row.split("the check saw ")[1].split(".")[0])
    assert saw == ["9 of them", "12 of them", "all of them", "all of them"]
    [row] = look("Delete `supply/`.", entries=ledger.entries())
    assert "2 files, the check looked into all of them." in row


def test_WT_2_what_was_refused_or_only_a_history_was_not_seen(shop, look, ledger):
    path = "supply/salt/BOOK.md"
    ledger.add("read_file", {"path": path}, "c", "1| refused: no", refused=True)
    ledger.add("file_history", {"path": path}, "c", f"1| no line of the file\n{path}:1| nor this")
    [row] = look(f"Delete {path}.", entries=ledger.entries())
    assert "1 line, the check saw none of it." in row


def test_WT_2_the_one_line_there_is_was_seen(shop, look, ledger):
    args = {"path": "supply/salt/BOOK.md"}
    ledger.add("read_file", args, shop.open().commit, run(shop.open(), "read_file", args))
    [row] = look("Delete salt/BOOK.md.", entries=ledger.entries())
    assert row.startswith("supply/salt/BOOK.md: 1 line, the check saw it. ")


def test_WT_2_a_line_that_was_cut_was_not_seen(shop, look, ledger):
    shop.commit("Long", **{"dist/app.min.js": "x" * 90_000, "dist/two.js": "first\n" + "y" * 90_000})
    repo = shop.open()
    for path in ("dist/app.min.js", "dist/two.js"):
        ledger.add("read_file", {"path": path}, repo.commit, run(repo, "read_file", {"path": path}))
    one, two = look("Delete dist/app.min.js and dist/two.js.", entries=ledger.entries(), other="x\n")
    assert "1 line, the check saw a part." in one
    assert "2 lines, the check saw 1 of them." in two
    [row] = look("Delete `dist/`.", entries=ledger.entries(), another="x\n")
    assert "2 files, the check looked into all of them." in row


@pytest.mark.parametrize("named", ["`load_orders`", "load_orders()", "`load_orders()`", "load_orders"])
def test_WT_2_a_name_in_the_code(look, named):
    assert look(f"You can remove {named} now.") == ["`load_orders`: in app/store.py:1, tools/check.py:1"]


def test_WT_2_a_name_in_the_code_behind_a_point_and_before_one(look):
    [row] = look("Remove `load_orders`.", **{"a.py": "store.load_orders()\n", "b.py": "load_orders.cache_clear()\n"})
    assert row == "`load_orders`: in a.py:1, app/store.py:1, b.py:1 and 1 more file"


def test_WT_2_names_that_are_only_code_between_signs(look):
    files = {"a.py": "loadOrders = LIMIT = app.store\n"}
    found = look("Set `LIMIT` to `True` and remove `loadOrders` and `app.store`, on macOS too, e.g. there.", **files)
    assert found == ["`LIMIT`: in a.py:1", "`loadOrders`: in a.py:1", "`app.store`: in a.py:1, tools/check.py:1"]


def test_WT_2_three_places_and_how_many_more(look):
    [row] = look("Remove `load_orders`.", **{f"uses/{n}.txt": "\nload_orders\n" for n in range(3)})
    assert row == "`load_orders`: in app/store.py:1, tools/check.py:1, uses/0.txt:2 and 2 more files"
    [row] = look("Remove `load_orders`.", **{"uses/2.txt": None})
    assert row.endswith("uses/0.txt:2 and 1 more file")


def test_WT_2_a_part_of_a_longer_name_is_another_name(look):
    other = "reload_orders load_orders_twice Load_orders\nold-first.md first.md5 my.first.md first.md.bak First.md\n"
    found = look("Remove `load_orders` and first.md.", **{"other.txt": other})
    assert len(found) == 2 and "other" not in "".join(found)


def test_WT_2_signs_in_a_name_are_only_signs(look):
    files = {"a/x+(1)[2].md": "x\n", "b.md": "see x+(1)[2].md\n", "c.md": "see x1.md\n"}
    [row] = look("Delete `a/x+(1)[2].md`.", **files)
    assert row.endswith("I found its name in b.md:1.")


def test_WT_2_names_from_the_rest_of_the_draft(books):
    said = warning("The old ones are `first.md` and `second.md`. You can delete both.", *books)
    assert said.startswith(OTHER) and names(rows(said)) == ["notes/old/first.md", "notes/old/second.md"]
    said = warning("`first.md` is still used.\nYou can delete `second.md`.", *books)
    assert said.startswith(LOOK) and names(rows(said)) == ["notes/old/second.md"]
    said = warning("一份是 first.md。可以删掉。", *books)
    assert said.startswith(OTHER) and names(rows(said)) == ["notes/old/first.md"]


def test_WT_2_the_line_of_evidence_is_no_sentence(books):
    for tail in (
        "Based on first.md:1. Checked against abc on 2026-12-27.",
        "依据：first.md:1。对照的是 abc，2026-12-27。",
    ):
        assert warning(f"You can delete it.\n\n{tail}", *books) == NOTHING


def test_WT_3_only_what_is_there_is_taken_from_another_sentence(books):
    assert warning("There was a `gone.py`. You can delete it.", *books) == NOTHING


def test_WT_2_a_file_without_an_ending(look):
    assert look("Drop the Makefile.") == [f"Makefile: 2 lines, the check saw none of them. {NOWHERE}"]


def test_WT_2_something_that_is_not_text(shop, books):
    (shop.root / "logo.png").write_bytes(b"\0\1\2")
    shop.git("add", "-A")
    shop.git("commit", "-qm", "Logo")
    [row] = rows(warning("Delete logo.png.", books[0], shop.git("rev-parse", "HEAD"), books[2]))
    assert row == f"logo.png: not a text file. {NOWHERE}"


def test_WT_2_links_to_it(shop, books):
    (shop.root / "docs" / "LINK.md").symlink_to("../notes/old/first.md")
    (shop.root / "olds").symlink_to("notes/old")
    (shop.root / "a.md").symlink_to("notes/old/second.md")
    (shop.root / "b.md").symlink_to("notes/old/second.md")
    shop.git("add", "-A")
    shop.git("commit", "-qm", "Links")
    where = books[0], shop.git("rev-parse", "HEAD"), books[2]
    [row] = rows(warning("Delete `first.md`.", *where))
    assert " docs/LINK.md is a link to it. I found its name in tools/check.py:2" in row
    [row] = rows(warning("Delete `notes/old/`.", *where))
    assert " olds is a link to it." in row
    [row] = rows(warning("Delete `second.md`.", *where))
    assert " a.md, b.md are links to it." in row
    [row] = rows(warning("Delete `docs/LINK.md`.", *where))
    assert row.startswith("docs/LINK.md: a link to notes/old/first.md.")


def test_WT_2_a_repository_inside_this_one(shop, books):
    shop.git("update-index", "--add", "--cacheinfo", f"160000,{books[1]},vendor/lib")
    shop.git("commit", "-qm", "Inside")
    found = rows(warning("Delete `vendor/lib` and first.md.", books[0], shop.git("rev-parse", "HEAD"), books[2]))
    assert found[0] == f"vendor/lib: I could not read it. {NOWHERE}" and names(found)[1] == "notes/old/first.md"


def test_WT_2_a_line_is_a_sentence_of_its_own(books):
    said = warning("The first one is `first.md`\nDelete `second.md`", *books)
    assert said.startswith(LOOK) and names(rows(said)) == ["notes/old/second.md"]


@pytest.mark.parametrize(
    ("said", "found"),
    [
        ("My Notes.md can be deleted.", ["docs/My Notes.md"]),
        ("Delete Notes.md.", ["my own/Notes.md", "ops/Notes.md"]),
        ("Delete app/x.py.", ["app/x.py"]),  # and not web/app/x.py
        ("Delete web/app/none.py.", ["web/app/none.py"]),  # it is not there, and that is what it says
        ("Delete other/app/x.py.", ["other/app/x.py"]),
        ("You can deploy, then delete `first.md`.", ["notes/old/first.md"]),
        ("Run `check docs` first, then delete `first.md`.", ["notes/old/first.md"]),
        ("Drop run_all.", ["bin/run_all"]),
        ("Drop old_ones and `log`.", ["old_ones/", "z/log"]),
        ("Delete `log/`.", ["log/"]),
        ("Delete vendor.old and first.md.", ["notes/old/first.md"]),
        ("把资料/旧的删掉吧。", ["资料/旧的/"]),
        ("把notes/old/删掉。", ["notes/old/"]),
        ("把log/删掉。", ["log/"]),
        ("把notes/gone.md删掉。", ["notes/gone.md"]),  # it is not there, and that is what it says
        ("删掉docs/index.md和first.md。", ["docs/index.md", "notes/old/first.md"]),
        ("删掉log/x.md和log/y.md。", ["log/x.md", "log/y.md"]),
        ("可以删掉" + "这" * 90 + "docs/index.md" + "里" * 90, ["docs/index.md"]),
    ],
)
def test_WT_2_which_one_is_meant(look, said, found):
    more = [
        "docs/My Notes.md",
        "ops/Notes.md",
        "my own/Notes.md",
        "app/x.py",
        "web/app/x.py",
        "bin/deploy",
        "bin/run_all",
    ]
    more += ["old_ones/a", "log/a", "z/log", "vendor.old/a", "资料/旧的/a.md"]
    if found == ["old_ones/", "z/log"]:
        more.remove("log/a")
    assert names(look(said, **dict.fromkeys(more, "x\n"))) == found


def test_WT_2_files_and_folders_of_one_name(look):
    both = {"a/log": "", "b/log": "", "c/log/x": "", "d/log/x": ""}
    assert look("Delete `log`.", **both) == ["log: 4 files and folders are called that"]


@pytest.mark.parametrize("path", ["notes/y.py", "notes/old/first.md.txt", "z/x:y.md"])
def test_WT_2_whoever_names_it(look, path):
    """Whatever the file is called that names it."""
    [row] = look("Delete first.md.", **{path: "\nfirst.md\nand first.md\n"})
    assert f"{path}:2" in row


def test_WT_2_not_itself(look):
    files = {"notes/old/first.md": "This is first.md\n", "log/a.md": "in log/\n"}
    first, log = look("Delete `first.md` and `log/`.", **files, **{"tools/check.py": ""})
    assert first == "notes/old/first.md: 1 line, the check saw none of it. I found its name in docs/index.md:1."
    assert log == f"log/: 1 file, the check looked into none of it. {NOWHERE}"


def test_WT_2_the_nearest_code_first(look):
    text = "first.md\n"
    files = {"a/x.py": text, "b/x.md": text, "notes/x.py": text, "notes/old/x.py": text, "tools/check.py": ""}
    [row] = look("Delete first.md.", **files)
    assert "I found its name in notes/old/x.py:1, notes/x.py:1, a/x.py:1 and 2 more files." in row


def test_WT_2_the_first_line_that_names_it(look):
    """The first that does for certain, even after one that may; and of those that may, the first."""
    lines = "import config\nimport config\n"
    files = {"config.py": "", "app/config.py": "", "a.py": lines, "b.py": f"{lines}# app/config.py\n# app/config.py\n"}
    _, below = look("Delete config.py.", **files)
    assert below == "app/config.py: empty. I found its name in b.py:3. It may also be meant in a.py:1."


def test_WT_2_two_words_for_what_may_be_meant(look):
    files = {"web/config.py": "", "app/config.py": "", "a.py": "import config\n", "b.md": "config.py\n"}
    first, _ = look("Delete config.py.", **files)
    assert first.endswith("Nothing names it for certain, but `config` or `config.py` may mean it in a.py:1, b.md:1.")


@pytest.mark.parametrize(
    ("line", "of_app", "of_web"),
    [
        (
            "app/a.md",
            "I found its name in r.txt:1.",
            "Nothing names it for certain, but `a.md` may mean it in r.txt:1.",
        ),
        ("web/app/a.md", NOWHERE, "I found its name in r.txt:1."),
        ("/srv/web/app/a.md", NOWHERE, "I found its name in r.txt:1."),
        ("other/a.md", NOWHERE, NOWHERE),
        (".a.md and x.a.md and a.md.bak and a-a.md", NOWHERE, NOWHERE),
    ],
)
def test_WT_2_one_path_that_is_the_end_of_another(look, line, of_app, of_web):
    app, web = look("Delete `a.md`.", **{"app/a.md": "", "web/app/a.md": "", "r.txt": f"{line}\n"})
    assert (app, web) == (f"app/a.md: empty. {of_app}", f"web/app/a.md: empty. {of_web}")


def test_WT_2_a_file_that_is_no_code_and_is_loaded(look):
    files = {"a/data.json": "1\n", "b/data.json": "1\n", "a/x.ts": "import d from './data.json'\n"}
    a, b = look("Delete data.json.", **files)
    assert a.endswith("I found its name in a/x.ts:1.")
    assert b.endswith("Nothing names it for certain, but `data.json` may mean it in a/x.ts:1.")


@pytest.mark.parametrize(
    ("line", "where", "said"),
    [
        ("ls notes/old", "go.sh", "I found its name in go.sh:1."),
        ("ls old/", "go.sh", "I found its name in go.sh:1."),
        ("the old one", "go.sh", NOWHERE),
        ("https://example.com/old/x", "go.sh", NOWHERE),
        ("import old", "read.md", NOWHERE),
        ('import "old"', "main.go", "Nothing names it for certain, but `old` may mean it in main.go:1."),
        ('x := "old"', "main.go", NOWHERE),
        ("import ol", "x.py", NOWHERE),
        ("import old.first.x", "x.py", "Nothing names it for certain, but `old` may mean it in x.py:1."),
        ("from notes.old.first import x", "x.py", "I found its name in x.py:1."),
        ("from .old.first import x", "notes/x.py", "I found its name in notes/x.py:1."),
    ],
)
def test_WT_2_who_names_a_folder(look, line, where, said):
    [row] = look("Delete `notes/old/`.", **{"tools/check.py": "", where: f"{line}\n"})
    assert row == f"notes/old/: 2 files, the check looked into none of them. {said}"


def test_WT_2_exactly_three_places(look):
    [row] = look("Remove `load_orders`.", **{"uses/0.txt": "load_orders\n"})
    assert row == "`load_orders`: in app/store.py:1, tools/check.py:1, uses/0.txt:1"


@pytest.mark.parametrize(
    "text",
    [
        "Please delete it.",
        "Delete `no_such_name`.",
        "Delete `/`, `.` and `..`.",
        "You can delete it in Node.js.",
        "删掉docs/没有.md。",
        "Set it to `False`.",
    ],
)
def test_WT_3_nothing_known_is_named(shop, books, text):
    books = books[0], shop.commit("Code", **{"a.js": "False = 1\n"}), books[2]
    assert warning(text, *books) == NOTHING


def test_WT_3_a_file_that_is_not_there(look):
    said = "`app/store.py` is what the job reads. You can delete `scripts/old_helper.py`, `gone.py` and docs/no.md."
    assert look(said) == [f"{name}: not in this commit" for name in ("scripts/old_helper.py", "gone.py", "docs/no.md")]


def test_WT_3_no_repository_any_more(books, tmp_path):
    said = f"{HEAD} I could not look at what depends on that."
    assert warning("Delete it.", str(tmp_path / "gone"), books[1], books[2]) == said
    assert warning("Delete it.", books[0], "0" * 40, books[2]) == said


@pytest.mark.parametrize(
    "why", [Refused("that took too long; ask for less"), OSError("too long"), ValueError("no letter")]
)
def test_WT_3_a_look_that_does_not_work(books, monkeypatch, why):
    def broken(*_, **__):
        raise why

    monkeypatch.setattr(touches, "lines_with", broken)
    assert warning("Delete first.md.", *books) == f"{HEAD} I could not look at what depends on that."


def test_WT_3_three_things_are_looked_at(look):
    *found, more = look("Delete `first.md`, `second.md`, `Makefile`, `docs/index.md` and `app/store.py`.")
    assert names(found) == ["notes/old/first.md", "notes/old/second.md", "Makefile"]
    assert more == "and 2 more, not looked at"
    *found, more = look(f"Delete {', '.join(f'`none{n}`' for n in range(11))}, `first.md` and `second.md`.")
    assert (names(found), more) == (["notes/old/first.md"], "and 1 more, not looked at")


def answer(shop, ledger, *facts: str) -> Report:
    args = {"path": "Makefile"}
    entry = ledger.add("read_file", args, shop.open().commit, run(shop.open(), "read_file", args))
    found = tuple(Finding(fact, (Evidence(entry.id, "1| all:\n2| \ttrue"),)) for fact in facts)
    return Report("What now?", shop.open().commit, Start.FRESH, (), found, entries=ledger.entries(), turns=2)


@pytest.fixture
def drafted(make, shop, ledger, books):
    """The flow, and the draft that waits for the owner after the model said these sentences."""

    def one(*texts: str):
        found = Looked(answer(shop, ledger, "One."), books[0])
        flow = make(says(*((text, ["F1"]) for text in texts)), look=lambda question, session: found)
        flow.take("Ev1", "What now?", THREAD)
        flow.work()
        return flow, flow.store.draft(flow.draft_id("Ev1"))

    return one


def touched(note: str) -> list[str]:
    return rows(note[note.index(HEAD) :])


def test_WT_4_beside_the_draft_and_not_in_it(drafted):
    _, draft = drafted("It is there.", "You can delete `flour/BOOK.md`.")
    assert touched(draft.note) == [FLOUR]
    assert HEAD not in draft.text and "the check saw" not in draft.text
    assert draft.digest == replace(draft, note="").digest


def test_WT_4_nothing_more_without_advice(drafted):
    _, draft = drafted("It is there.", "Two of them are old.")
    assert HEAD not in draft.note and FOOT not in draft.note


def test_WT_4_only_what_is_in_the_draft_counts(drafted):
    """The sentence with the advice is left out, so there is nothing to warn of. And it comes after everything else."""
    _, draft = drafted("It is there.", "Delete it, see https://example.com/x.")
    assert "Left out of the draft: 1 sentence" in draft.note and HEAD not in draft.note


def test_WT_4_after_the_other_notes(drafted):
    """They are cut first when there is no room, and this is the longest."""
    _, draft = drafted("You can delete first.md.", "See https://example.com/x.")
    assert draft.note.startswith("Left out of the draft: 1 sentence") and draft.note.endswith(f"\n{FOOT}")


def test_WT_4_an_edit_that_takes_the_advice_out(drafted):
    flow, draft = drafted("It is there.", "You can delete `first.md`.", "See https://example.com/x.")
    _, mine = flow.edit(draft.id, draft.digest, "chi", "It is there.")
    assert mine.note == without(draft.note) != draft.note
    assert mine.note.startswith("Left out of the draft: 1 sentence") and HEAD not in mine.note


def test_WT_4_an_edit_that_brings_advice(drafted):
    """What the check saw is not known any more, so nothing is said about that."""
    flow, draft = drafted("It is there.")
    _, mine = flow.edit(draft.id, draft.digest, "chi", "Delete `flour/BOOK.md` and `notes/old/`.")
    assert [row.split(". ")[0] for row in touched(mine.note)] == [
        "supply/flour/BOOK.md: 21 lines",
        "notes/old/: 2 files",
    ]
    _, mine = flow.edit(mine.id, mine.digest, "chi", "Delete `first.md`.")
    assert names(touched(mine.note)) == ["notes/old/first.md"] and mine.note.count(HEAD) == 1


@pytest.mark.parametrize(
    "said", [NOTHING, f"{HEAD} I could not look at what depends on that.", f"{LOOK}\n   a: b\n   c\n{FOOT}"]
)
def test_WT_4_only_this_is_taken_out_of_the_note(said):
    assert without(f"one\n{said}\ntwo") == "one\ntwo"
    assert without(said) == "" and without("one\n\ntwo") == "one\n\ntwo"


def test_WT_4_names_cannot_do_anything(look):
    odd = f"x/{KEY}/a\x1b[2K\nb.md"
    [row] = look("Delete `first.md`.", **{odd: "first.md\n", "plain.md": "second.md\n"})
    assert KEY not in row and "\x1b" not in row and MASK in row and "a\ufffd[2K b.md:1" in row


def test_WT_4_long_names_leave_room_for_the_rest(look):
    deep = "/".join(["a" * 100] * 6)
    [row] = look("Delete `first.md`.", **{f"{deep}/{n}/{'b' * 100}.md": "first.md\n" for n in range(3)})
    first = f"{deep}/0/{'b' * 100}.md:1"
    assert len(row) < 700 and f" {first[:80]} … {first[-80:]}, " in row
    [row] = look("Delete `second.md`.", **{f"{'c' * 156}.x": "second.md\n"})
    assert f" in {'c' * 156}.x:1" in row


def test_WT_4_the_commit_that_was_checked(shop, books):
    shop.commit("Later", **{"notes/old/first.md": None, "late.md": "second.md\n"})
    assert "1 line" in warning("Delete `first.md`.", *books)
    assert "late" not in warning("Delete `second.md`.", *books)


def test_WT_4_nothing_a_repository_says_makes_git_run_a_program(shop, books, tmp_path):
    ran = tmp_path / "ran"
    commit = shop.commit("Attributes", **{".gitattributes": "*.md diff=x\n"})
    shop.git("config", "diff.x.textconv", f"touch {ran};")
    shop.git("config", "core.fsmonitor", f"touch {ran};")
    warning("Delete `first.md`.", books[0], commit, books[2])
    assert not ran.exists()
