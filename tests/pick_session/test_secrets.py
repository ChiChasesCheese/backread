"""What must not be stored or sent, and what must not be mistaken for it.

The samples are put together here, never written out: a scanner that reads this file should find nothing.
"""

from __future__ import annotations

import random
import sqlite3
import string
import time
from pathlib import Path

import pytest
from days import day

from backread import index as index_module
from backread import redact as rules
from backread.cli import main
from backread.judge import by_model
from backread.model import Outcome
from backread.note import write_note
from backread.pick import pick
from backread.redact import MASK, redact
from backread.sessions import read_session

WORD, HEX, SMALL = string.ascii_letters + string.digits, "0123456789abcdef", string.ascii_lowercase + string.digits
SHAPES = {
    "google": ("AIza", WORD, 35),
    "google oauth": ("GOCSPX-", WORD, 28),
    "aws, no digit": ("AKIA", string.ascii_uppercase, 16),
    "gitlab": ("glpat-", WORD, 20),
    "gitlab runner": ("glrt-", WORD, 20),
    "hugging face": ("hf_", string.ascii_letters, 34),
    "npm": ("npm_", SMALL, 36),
    "pypi": ("pypi-", WORD, 80),
    "sendgrid": ("SG.", WORD, 66),
    "stripe, short": ("sk_test_", WORD, 10),
    "digitalocean": ("dop_v1_", HEX, 64),
    "databricks": ("dapi", HEX, 32),
    "shopify": ("shpat_", HEX, 32),
    "airtable": ("pat" + "aB3" * 4 + "xY.", HEX, 64),
    "linear": ("lin_api_", SMALL, 40),
    "vault": ("hvs.", WORD, 95),
    "openai": ("sk-proj-", WORD, 74),
    "nobody's, mixed": ("", WORD, 40),
    "nobody's, small": ("", SMALL, 40),
}


def made_up(shape: str, seed: int) -> str:
    start, letters, length = SHAPES[shape]
    dice = random.Random(f"{shape}{seed}")
    return start + "".join(dice.choices(letters, k=length))


@pytest.mark.parametrize("shape", [name for name in SHAPES if "nobody" not in name])
def test_SK_1_known_shapes(shape):
    for seed in range(50):
        secret = made_up(shape, seed)
        for text in (f"I put {secret} in the config", f"see ({secret}).", f'curl "https://x.example/?q={secret}"'):
            assert secret[len(SHAPES[shape][0]) :] not in redact(text), text


@pytest.mark.parametrize("shape", [name for name in SHAPES if "nobody" in name])
def test_SK_1_a_long_random_string_of_no_known_shape(shape):
    """This net goes by chance, so it is held to a share and not to every one."""
    caught = sum(redact(f"use {made_up(shape, seed)} here") == f"use {MASK} here" for seed in range(500))
    assert caught >= 490


def in_twos(changes: int, length: int) -> str:
    """Two small letters, two capitals, two digits and so on, with this many changes, and the rest alike."""
    runs = ["qqKK33"[2 * (n % 3) :][:2] for n in range(changes + 1)]
    return "".join(runs) + runs[-1][0] * (length - 2 * len(runs))


@pytest.mark.parametrize(
    ("word", "too_random"),
    [
        (in_twos(9, 24), True), (in_twos(8, 24), False),  # a third of its letters and a little more
        ("qqKK33qqKK33-q-K-3-qqK33", True), ("qqKK33qqKK33-q-K-3-q-K33", False),  # 20 letters, 19 letters
        ("qqKK33qqKK33-qqKK33qqKK3", True), ("qqKK33qqKK3-qqKK33qqKK3-q", False),  # one piece of 12
        ("qqKK33qqKK33qqKK33-zz-zz", True),  # the longest piece counts, not the last one
        ("qqqq3333qqqq3333qqqq3333", True), ("qqqq3333qqqq3333qqqqqqqq", False),  # without capitals: a fifth
        ("qqqq3333qqqq3333qqqq333-q", False), ("zz-0a1b2c3d4e5f0a1b2c3d4e5f", False),  # 23 letters; a commit in a name
        ("qqqqqq33qqqqqq33qqqqqK33", True), ("qqqqqq33qqqqqq33qqqqKK33", False),  # one capital is chance, two are not
        ("DeepSeek-R1-Distill-Qwen-7B", False), ("0123456789abcdef0123456789abcdef", False),
    ],
)  # fmt: skip
def test_SK_1_what_is_too_random_for_a_name(word, too_random):
    assert rules._random(word) is too_random
    assert (redact(f"see {word} there") == f"see {MASK} there") is too_random


@pytest.mark.parametrize(
    ("text", "too_random"),
    [
        (in_twos(15, 32), True), (in_twos(14, 32), False),
        (("q3" * 14) + "KKqq", True), (("q3" * 14) + "Kqqq", False),
        ("com/shop/orders/v2/OrderMapperV2/Impl", False),
    ],
)  # fmt: skip
def test_SK_1_what_could_be_a_path_has_to_change_more_often(text, too_random):
    assert rules._random_base64(text) is too_random


@pytest.mark.parametrize("before", ["\\n", "%3D", "\\u003d", "\x1b[32m", "\x1b[1;32m", "\x1b[m", "用", "="])
def test_SK_1_where_no_space_stands_before_it(before):
    for shape in ("google", "aws, no digit", "shopify", "digitalocean", "stripe, short"):
        secret = made_up(shape, 5)
        assert redact(f'{{"log": "id{before}{secret}"}}') == f'{{"log": "id{before}{MASK}"}}'


PASSWORD = "hunter" + "2222"


@pytest.mark.parametrize(
    "text",
    [
        "password: {}",
        '{{"password": "{}"}}',
        '{{\\"password\\": \\"{}\\"}}',
        "**Password:** {}",
        "**密码**：{}",
        "密码是 {}",
        "口令：`{}`",
        "the password is {}",
        "DB_PWD={}",
        "Uid=sa;Pwd={};",
        "SECRET_KEY={}",
        "SECRET_KEY_BASE={}",
        "PASSPHRASE={}",
        "deploy --password {}",
        "redis://:{}@cache:6379",
        "postgres://shop:{}@db/shop",
        "Authorization: Basic {}",
        "curl -s -u " + "admin:{} https://x.example",
    ],
)
def test_SK_1_a_word_that_announces_one(text):
    assert PASSWORD not in redact(text.format(PASSWORD)) and MASK in redact(text.format(PASSWORD))


@pytest.mark.parametrize(
    "password",
    ["Summer(2024)!", "welcome(1)to", "<Tr0ub4dor>", "{hunter2;2222}", "{4b8f9c1122}", "self.hunter2", "$(hunter2)"],
)
def test_SK_1_a_password_that_begins_like_code(password):
    assert password not in redact(f"password: {password}") and "2" not in redact(f"password: {password}")[:20]


def test_SK_1_a_password_with_signs_is_masked_whatever_it_looks_like():
    dice, signs = random.Random(7), string.ascii_letters + string.digits + "!#$%&()*+-./<=>?@[]^_{|}~"
    left = [p for _ in range(5000) if (p := "".join(dice.choices(signs, k=16))) in redact(f"password: {p}")]
    assert not left


def test_SK_1_half_base64_with_its_signs():
    """An AWS secret access key next to its id, as the console hands it out."""
    dice = random.Random(3)
    keys = ["".join(dice.choices(WORD + "+/", k=40)) for _ in range(500)]
    assert sum(key in redact(f"{made_up('aws, no digit', n)},{key}") for n, key in enumerate(keys)) <= 25


@pytest.mark.parametrize(
    "unit", ["a", "0123456789abcdef", "sk-a", "eyJ-", "password", "token:a(", "a/", "看", '\n\n"', "\\"]
)
def test_SK_1_a_very_long_line_does_not_take_long(unit):
    """A dump in one line. Time that grows with the square of its length would be minutes here."""
    began = time.monotonic()
    redact(unit * (200_000 // len(unit)))
    assert time.monotonic() - began < 3


def test_SK_1_it_does_not_reach_the_index(desk):
    secret = made_up("google", 1)
    desk.session("leaky", day(9, 1), ("user", f"the projector app uses {secret}"), ("assistant", f"I see {secret}."))
    desk.build()
    assert secret.encode() not in b"".join(p.read_bytes() for p in desk.index.parent.glob("index.db*"))
    assert MASK in desk.ask("projector app").candidates[0].excerpts[0].text


@pytest.mark.parametrize(
    "text",
    [
        "commit 3f786850e387550fdab836ed7e6dc881de23001b broke it",
        "sha256:" + "9f86d081884c7d65" * 4,
        "session 123e4567-e89b-42d3-a456-426614174000",
        "pod thumbnails-api-7d9f8b6c5d-x2x4z was evicted",
        "DeepSeek-R1-Distill-Qwen-7B and Llama-3.3-70B-Instruct",
        "drop pk_customer_account_index, then PIC-1234-retry-v2-with-backoff",
        "handbook/core/garden/chapters/16_winter_greenhouse.md",
        "ab-cd-lending-library-returns-7-open-shelves",
        "test_CL_3_a_send_and_a_switch_at_the_same_moment_cannot_both_win",
        "token = self.get_token()",
        "password=os.getenv('SMTP_PASS')",
        "ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}",
        "api_key: <your key here>",
        "password = getpass.getpass(\n    prompt)",
        "export TOKEN=$(pass show slack/bot)",
        'f"token={token}"',
        "PWD=/home/someone/project",
        "密钥：存储方式为什么不同",
        "src/main/java/com/shop/catalog/ShelfMapperV2Impl",
    ],
)
def test_SK_2_what_a_question_about_code_needs_is_kept(text):
    assert redact(text) == text


def test_SK_2_masking_twice_changes_nothing_more():
    text = f"password: hunter2222, {made_up('google', 2)}, Authorization: Bearer {made_up('npm', 3)}, https://a:bcd@e"
    assert redact(redact(text)) == redact(text) and redact(text).count(MASK) == 4


def test_SK_3_a_quote_is_still_found_after_masking(desk, play, monkeypatch, tmp_path):
    """The model quotes what it was shown, and that was masked once more on its way."""
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path))
    said = "It failed because API_TOKEN=<your-token> and SECRET=<old one> were never replaced."
    path = desk.session("a", day(9, 1), ("user", "why does the projector deploy fail?"), ("assistant", said))
    desk.build()

    def shown(run: dict) -> str:
        return next(line for line in run["prompt"].splitlines() if line.startswith("agent: ")).removeprefix("agent: ")

    play.will(verdicts=[{"candidate": "A", "answers": "no", "quote": "", "reason": "x"}])
    main(["pick", "projector deploy fail", "--judge", "claude"])
    record = shown(play.runs[-1])
    judge = by_model(
        lambda *_: {
            "verdicts": [{"candidate": "A", "answers": "yes", "quote": record, "reason": "r"}],
            "overturned": [],
        }
    )
    assert pick(desk.index, "projector deploy fail", day(9, 2), judge).outcome is Outcome.PICKED
    claim = {"text": "It was never replaced.", "quote": record, "recheck": ""}
    assert write_note(lambda *_: {"claims": [claim], "not_when": ""}, read_session(path)).claims


@pytest.fixture
def old_index(desk, monkeypatch) -> str:
    """An index made when the rules did not know the shape. The session's file is gone by now."""
    secret = made_up("google", 4)
    path = desk.session("old", day(9, 1), ("user", f"{secret} projector"), ("assistant", "It was the cable."))
    desk.session("other", day(9, 2), ("user", "printer jam"), ("assistant", "It was the tray."))
    with monkeypatch.context() as then:
        then.setattr(index_module, "redact", lambda text: text)
        then.setattr(index_module, "RULES", "earlier")
        desk.build()
    path.unlink()
    return secret


def test_SK_3_a_prompt_is_masked_on_its_way_out(old_index, desk, play, tmp_path, monkeypatch):
    monkeypatch.setenv("BACKREAD_HOME", str(tmp_path))
    play.will(verdicts=[{"candidate": "A", "answers": "no", "quote": "", "reason": "x"}])
    assert old_index in desk.ask("projector cable").candidates[0].excerpts[0].text
    assert main(["pick", "projector cable?", "--judge", "claude"]) == 0
    first, whole_list = play.runs
    assert (
        "It was the cable." in first["prompt"]
        and MASK in first["prompt"]
        and "It was the tray." in whole_list["prompt"]
    )
    assert main(["pick", "zebra", "--judge", "claude"]) == 0
    assert f"{MASK} projector | It was the cable." in play.runs[-1]["prompt"]  # in the list too
    assert old_index not in str(play.runs)


def test_SK_4_an_index_from_before_is_masked_again(old_index, desk):
    before = desk.index.read_bytes()
    assert old_index.encode() in before
    assert desk.build().read == 0
    files = b"".join(p.read_bytes() for p in Path(desk.index.parent).glob("index.db*"))
    assert old_index.encode() not in files and old_index.lower().encode() not in files
    [one] = desk.ask("projector cable").candidates
    assert one.excerpts[0].text == f"{MASK} projector"
    db = sqlite3.connect(desk.index)
    assert db.execute("SELECT count(*) FROM words WHERE words MATCH ?", (f'"{old_index.lower()}"',)).fetchone() == (0,)
    db.close()
    [other] = desk.ask("printer tray").candidates  # and what had no secret in it is as it was
    assert (other.session_id, other.title) == ("other", "printer jam")
    assert [e.text for e in other.excerpts] == ["printer jam", "It was the tray."]


def test_SK_4_an_older_program_that_is_still_running(desk, monkeypatch):
    """The background service keeps its old code until it is started again. What it adds is masked afterwards."""
    desk.session("a", day(9, 1), ("user", "why"), ("assistant", "because"))
    desk.build()
    secret = made_up("google", 6)
    with monkeypatch.context() as older:
        older.setattr(index_module, "redact", lambda text: text)
        known = sqlite3.connect(desk.index).execute("SELECT value FROM meta WHERE key = 'masked_by'").fetchone()
        desk.session("b", day(9, 2), ("user", f"{secret} projector"), ("assistant", "The cable."))
        desk.build(now=day(9, 3))
        with sqlite3.connect(desk.index) as db:  # it does not know the mark, so it leaves it as it was
            db.execute("UPDATE meta SET value = ? WHERE key = 'masked_by'", known)
    assert secret.encode() in desk.index.read_bytes()
    desk.build(now=day(9, 4))
    assert secret.encode() not in desk.index.read_bytes()


def test_SK_4_stopped_before_the_file_was_written_anew(old_index, desk, monkeypatch):
    with monkeypatch.context() as stopped:
        stopped.setattr(index_module, "_scrub", lambda db: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            desk.build()
    written = []
    monkeypatch.setattr(index_module, "_scrub", written.append)
    desk.build()
    desk.build()
    assert len(written) == 1


def test_SK_4_it_is_done_once(desk, monkeypatch):
    desk.session("a", day(9, 1), ("user", "why"), ("assistant", "because"))
    desk.build()
    monkeypatch.setattr(index_module, "redact", lambda text: pytest.fail("nothing new to mask"))
    desk.build()
