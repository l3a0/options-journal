"""The built page, run by Node against a stand-in for the browser. See js/page.test.js."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from options_journal import build, sample

TESTS = Path(__file__).parent / "js" / "page.test.js"


def replies():
    """What SnapTrade's two tools return for the sample accounts, by account id."""
    ids = {a["label"]: a["id"] for a in sample.CONFIG["accounts"]}
    history = {
        ids[label]: {"account_id": ids[label], "activities": rows}
        for label, rows in sample.activities().items()
    }
    held = {i: {"account_id": i, "option_positions": []} for i in ids.values()}
    for p in sample.live():
        contract = {
            "ticker": p["ticker"],
            "strike_price": p["strike"],
            "expiration_date": p["expiry"],
            "option_type": p["kind"],
            "underlying_symbol": {"symbol": p["underlying"]},
        }
        held[ids[p["account"]]]["option_positions"].append(
            {
                "symbol": {"option_symbol": contract},
                "units": p["units"],
                "price": p["price"],
                "average_purchase_price": p["avg"],
            }
        )
    return {"activities": history, "option_positions": held}


# On both sides of UTC, because a date taken in the wrong zone is right on one of them.
@pytest.mark.parametrize("zone", ["America/New_York", "Asia/Tokyo"])
def test_the_page_in_a_browser(tmp_path, zone):
    page, saved = tmp_path / "sample.html", tmp_path / "replies.json"
    build.main(["--sample", "--out", str(page)])
    saved.write_text(json.dumps(replies()), "utf-8")
    env = os.environ | {"JOURNAL_PAGE": str(page), "JOURNAL_REPLIES": str(saved)}
    env["TZ"] = zone
    ran = subprocess.run(
        ["node", "--test", str(TESTS)], capture_output=True, text=True, env=env, check=False
    )
    assert ran.returncode == 0, ran.stdout[-6000:] + ran.stderr[-2000:]


def test_the_totals_of_a_built_page_are_printed(tmp_path):
    """The refresh skill reads these before it updates the page anyone sees.

    The Python engine removed for issue #13 gave the sample the same count and total.
    """
    page = tmp_path / "sample.html"
    build.main(["--sample", "--out", str(page)])
    ran = subprocess.run(
        ["node", str(TESTS.with_name("totals.js")), str(page)], capture_output=True, text=True
    )
    assert ran.stdout == (
        "91 trades closed in 2026, -9199.10 in all, "
        "latest trade: Account A 2026-12-10, Account B 2026-10-15\n"
    )
    page.write_text(page.read_text("utf-8").replace('"history":', '"lost":'), "utf-8")
    broken = subprocess.run(
        ["node", str(TESTS.with_name("totals.js")), str(page)], capture_output=True
    )
    assert broken.returncode != 0
