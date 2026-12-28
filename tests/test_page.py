"""The built page, run by Node against a stand-in for the browser. See js/page.test.js."""

import json
import os
import subprocess
from pathlib import Path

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


def test_the_page_in_a_browser(tmp_path):
    page, saved = tmp_path / "sample.html", tmp_path / "replies.json"
    build.main(["--sample", "--out", str(page)])
    saved.write_text(json.dumps(replies()), "utf-8")
    env = os.environ | {"JOURNAL_PAGE": str(page), "JOURNAL_REPLIES": str(saved)}
    env["TZ"] = "America/New_York"  # so that late evening is already tomorrow in UTC
    ran = subprocess.run(
        ["node", "--test", str(TESTS)], capture_output=True, text=True, env=env, check=False
    )
    assert ran.returncode == 0, ran.stdout[-6000:] + ran.stderr[-2000:]
