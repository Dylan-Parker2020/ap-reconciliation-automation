"""Reconcile AP payments to the bank statement.

    python run_recon.py            # offline
    python run_recon.py --ai       # Claude writes the month-end memo
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pandas as pd

from recon.matcher import reconcile, score_against_key
from recon.report import ai_memo, offline_memo, time_model, write

HERE = Path(__file__).parent


def main(argv=None) -> dict:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ledger", default=HERE / "data" / "ap_payments.csv")
    p.add_argument("--bank", default=HERE / "data" / "bank_statement.csv")
    p.add_argument("--answer-key", default=HERE / "data" / "answer_key.json")
    p.add_argument("--time-study", default=HERE / "data" / "time_study.json")
    p.add_argument("--out", default=HERE / "output")
    p.add_argument("--ai", action="store_true")
    a = p.parse_args(argv)

    t0 = time.perf_counter()
    ledger = pd.read_csv(a.ledger, dtype={"check_no": str})
    bank = pd.read_csv(a.bank, dtype={"check_no": str})
    res = reconcile(ledger, bank)
    runtime = time.perf_counter() - t0

    m = res["matches"]
    non_exact = int((~m["rule"].str.startswith(("1", "2"))).sum()) + len(res["outstanding"]) + len(res["unrecorded"])
    exceptions = len(res["outstanding"]) + len(res["unrecorded"])
    t = time_model(json.loads(Path(a.time_study).read_text()), len(bank), non_exact, exceptions, runtime)
    key = Path(a.answer_key)
    score = score_against_key(res, json.loads(key.read_text())) if key.exists() else None
    memo = ai_memo(res, t) if a.ai else offline_memo(res, t)
    write(res, t, score, Path(a.out), memo)

    print(f"{len(ledger):,} AP payments vs {len(bank):,} bank lines in {runtime:.1f}s")
    print(m["rule"].value_counts().sort_index().to_string())
    print(f"Outstanding: {len(res['outstanding'])}   Unrecorded bank items: {len(res['unrecorded'])}")
    if score:
        print(f"Against answer key: {score['correct']}/{score['true_matches']} matches correct, {score['wrong']} wrong")
    print(f"Time model: {t['before_hours']:.1f} h manual -> {t['after_hours']:.1f} h automated "
          f"({t['reduction']:.0%} less, {t['hours_saved_per_year']:.0f} h/year)")
    return {"result": res, "time": t, "score": score, "runtime": runtime}


if __name__ == "__main__":
    main()
