"""Opt-in live Lyzr evaluation using read-only synthetic SQLite data."""
import argparse
from collections import defaultdict
from contextlib import closing
import csv
import json
import os
from pathlib import Path
import sqlite3

from fastapi import HTTPException

from stage06_agent import preview

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Explicitly use Lyzr credits for up to 20 requests.")
    parser.add_argument("--database", type=Path, default=ROOT / "yuktiflow-stage10.db")
    args = parser.parse_args()
    missing = [key for key in ("LYZR_API_KEY","LYZR_AGENT_ID","LYZR_USER_ID") if not os.getenv(key)]
    if missing or not args.live:
        print("Live scores pending. Missing: " + (", ".join(missing) or "explicit --live flag"))
        return 2

    with (ROOT / "lyzr_evaluation.csv").open(encoding="utf-8-sig", newline="") as source:
        cases = list(csv.DictReader(source))
    totals = defaultdict(lambda: {"cases":0,"extractionCorrect":0,"toolSelectionCorrect":0,"providerFailures":0})
    failures = []
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        shg = db.execute("SELECT id FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone()[0]
        for case in cases:
            row = totals[case["language"]]
            row["cases"] += 1
            try:
                result = preview(db, shg, case["message"])
            except HTTPException as error:
                row["providerFailures"] += 1
                failures.append({"id":case["id"],"code":error.detail.get("code")})
                continue
            actual = result["draft"]
            correct = (actual["orderId"],actual["type"]) == (case["order_id"],case["type"])
            tools_correct = set(result["investigation"]) == set(filter(None,case["tools"].split("|")))
            row["extractionCorrect"] += correct
            row["toolSelectionCorrect"] += tools_correct
            if not correct or not tools_correct:
                failures.append({"id":case["id"],"extractionCorrect":correct,"toolSelectionCorrect":tools_correct})
    for row in totals.values():
        row["extractionAccuracy"] = row["extractionCorrect"] / row["cases"]
        row["toolSelectionAccuracy"] = row["toolSelectionCorrect"] / row["cases"]
    print(json.dumps({"byLanguage":dict(totals),"failures":failures}, indent=2, ensure_ascii=False))
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
