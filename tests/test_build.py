"""Reading the saved replies, and refusing the ones a page cannot be built from."""

import json
import os

import pytest

from options_journal import build, sample

ACCOUNTS = sample.CONFIG["accounts"]


@pytest.fixture
def home(tmp_path):
    """A settings file and a data folder shaped like the real ones."""
    accounts = [{"id": a["id"], "label": a["label"]} for a in ACCOUNTS]
    save(tmp_path / "config.json", {"year": 2026, "accounts": accounts})
    (tmp_path / "activities").mkdir()
    for account, rows in zip(ACCOUNTS, sample.activities().values(), strict=True):
        reply(tmp_path, account["id"], rows, name=f"{account['label']}.txt")
    save(tmp_path / "positions.json", {"positions": sample.positions()})
    return tmp_path


def save(path, value):
    path.write_text(json.dumps(value), "utf-8")


def reply(home, account_id, rows, *, name, age=0):
    path = home / "activities" / name
    save(path, {"result": json.dumps({"account_id": account_id, "activities": rows})})
    when = path.stat().st_mtime - age
    os.utime(path, (when, when))


def run(home):
    paths = ["--config", str(home / "config.json"), "--data", str(home)]
    build.main([*paths, "--today", sample.TODAY])
    return (home / "build" / "journal.html").read_text("utf-8")


def shown(home):
    return {t["account"] for t in block(run(home), "seed-data")["trades"]}


def block(page, name):
    return json.loads(page.split(f'id="{name}">')[1].split("</script>")[0])


def test_saved_replies_build_the_same_trades_as_the_sample(home, tmp_path):
    build.main(["--sample", "--out", str(tmp_path / "sample.html")])
    expected = (tmp_path / "sample.html").read_text("utf-8")
    assert block(run(home), "seed-data") == block(expected, "seed-data")


def test_the_newest_reply_for_an_account_wins(home):
    first = ACCOUNTS[0]["id"]
    reply(home, first, [], name="zz-older.json", age=500)
    assert shown(home) == {"Account A", "Account B"}
    reply(home, first, [], name="A-newer.json", age=-500)
    assert shown(home) == {"Account B"}


def test_a_short_gains_when_its_price_falls():
    contract = sample.ticker("DEMO 2027-01-15 P 200")
    rows = [["Account A", contract, units, 1.0, 150.0] for units in (2, -2)]
    priced = build.price_positions(rows, {"Account A"}, "rows")
    assert [p["pl"] for p in priced] == [-100.0, 100.0]


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (lambda h: (h / "config.json").unlink(), "No such file"),
        (lambda h: save(h / "config.json", {"year": 2026}), "needs an accounts list"),
        (lambda h: save(h / "config.json", {"accounts": ACCOUNTS}), "four-digit year"),
        (
            lambda h: save(h / "config.json", {"year": 2026, "accounts": [ACCOUNTS[0]] * 2}),
            "two accounts share one id",
        ),
        (lambda h: (h / "activities" / "Account B.txt").unlink(), "no saved activities for"),
        (lambda h: save(h / "activities" / "x.json", {"error": "denied"}), "not a saved"),
        (lambda h: save(h / "positions.json", []), "needs a positions list"),
        (lambda h: save(h / "positions.json", {"positions": [["Account A"]]}), "position 1"),
        (
            lambda h: save(h / "positions.json", {"positions": [["Account A", "DEMO", 1, 1, 1]]}),
            "no option ticker",
        ),
    ],
)
def test_bad_input_stops_the_build_and_writes_no_page(home, spoil, message):
    spoil(home)
    with pytest.raises(SystemExit, match=message):
        run(home)
    assert not (home / "build" / "journal.html").exists()


def test_text_in_the_data_cannot_end_its_script_block():
    snapshot = {"trades": [{"market": "</script><script>alert(1)"}]}
    page = build.render(sample.CONFIG, snapshot)
    assert block(page, "seed-data") == snapshot


def test_a_built_page_goes_outside_the_repository_by_default():
    assert ".local/share" in str(build.DATA)
