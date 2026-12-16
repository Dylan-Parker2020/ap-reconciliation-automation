"""Four matching passes, strictest first. Every match records which rule made it,
so a reviewer can see why two lines were paired."""
from __future__ import annotations

import itertools
import re
from difflib import SequenceMatcher

import pandas as pd

DATE_WINDOW = 4          # days between AP payment date and bank post date (ACH / wire)
CHECK_WINDOW = 45        # checks can clear weeks later
NAME_MIN = 0.55          # name similarity needed when amount and date already agree
FEE_RANGE = (5.0, 50.0)  # wire fees the bank deducts on top of the payment
STOP = {"INC", "LLC", "CO", "CORP", "COMPANY", "GROUP", "ACH", "PMT", "WIRE", "OUT"}
ABBREV = {"CONSLTG": "CONSULTING", "LOGISTCS": "LOGISTICS"}


def norm_name(s: str) -> str:
    words = re.sub(r"[^A-Z ]", " ", s.upper()).split()
    return " ".join(ABBREV.get(w, w) for w in words if w not in STOP)


def name_sim(a: str, b: str) -> float:
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return 0.0
    if b.startswith(a[: len(b)]) or a.startswith(b):  # truncated bank descriptions
        return max(0.9, SequenceMatcher(None, a, b).ratio())
    return SequenceMatcher(None, a, b).ratio()


def reconcile(ledger: pd.DataFrame, bank: pd.DataFrame) -> dict:
    ledger = ledger.copy(); bank = bank.copy()
    ledger["pay_date"] = pd.to_datetime(ledger["pay_date"]); bank["post_date"] = pd.to_datetime(bank["post_date"])
    open_l = set(ledger["payment_id"]); open_b = set(bank["bank_id"])
    L = ledger.set_index("payment_id"); B = bank.set_index("bank_id")
    matches: list[dict] = []

    def take(rule, bids, pids, note=""):
        open_b.difference_update(bids); open_l.difference_update(pids)
        bank_amt = float(B.loc[list(bids), "amount"].sum()); led_amt = float(L.loc[list(pids), "amount"].sum())
        matches.append({"rule": rule, "bank_ids": ", ".join(bids), "payment_ids": ", ".join(pids),
                        "vendor": L.loc[pids[0], "vendor"], "bank_amount": round(bank_amt, 2),
                        "ledger_amount": round(led_amt, 2), "variance": round(bank_amt - led_amt, 2), "note": note})

    # Pass 1: check number and amount
    chk = bank[bank["check_no"].fillna("").astype(str).str.len() > 0]
    lchk = ledger[ledger["check_no"].fillna("").astype(str).str.len() > 0]
    lchk = lchk.set_index(lchk["check_no"].astype(str))
    for b in chk.itertuples():
        key = str(b.check_no).split(".")[0]
        if key in lchk.index:
            p = lchk.loc[key]
            if abs(p["amount"] - b.amount) < 0.005 and p["payment_id"] in open_l:
                take("1 Check number + amount", [b.bank_id], [p["payment_id"]])

    # Pass 2: same amount, close date, similar name (best pair first)
    cands = []
    for b in bank[bank["bank_id"].isin(open_b)].itertuples():
        same = ledger[(ledger["payment_id"].isin(open_l)) & ((ledger["amount"] - b.amount).abs() < 0.005)]
        for p in same.itertuples():
            lag = (b.post_date - p.pay_date).days
            if 0 <= lag <= DATE_WINDOW:
                s = name_sim(p.vendor, b.description)
                if s >= NAME_MIN:
                    cands.append((s, -lag, b.bank_id, p.payment_id))
    for s, _, bid, pid in sorted(cands, reverse=True):
        if bid in open_b and pid in open_l:
            take("2 Amount + date + name", [bid], [pid], f"name similarity {s:.2f}")

    # Pass 3: wire with bank fee added
    for b in bank[bank["bank_id"].isin(open_b) & bank["description"].str.startswith("WIRE")].itertuples():
        wires = ledger[ledger["payment_id"].isin(open_l) & (ledger["method"] == "WIRE")]
        diff = b.amount - wires["amount"]
        hit = wires[(diff >= FEE_RANGE[0]) & (diff <= FEE_RANGE[1])]
        hit = [p for p in hit.itertuples() if 0 <= (b.post_date - p.pay_date).days <= DATE_WINDOW and name_sim(p.vendor, b.description) >= NAME_MIN]
        if len(hit) == 1:
            take("3 Wire + bank fee", [b.bank_id], [hit[0].payment_id], f"fee {b.amount - hit[0].amount:.2f} to post to bank charges")

    # Pass 4: one bank line equals 2-3 ledger payments to the same vendor
    for b in bank[bank["bank_id"].isin(open_b)].itertuples():
        pool = ledger[ledger["payment_id"].isin(open_l) & (ledger["method"] == "ACH")]
        pool = pool[pool["vendor"].map(lambda v: name_sim(v, b.description) >= 0.75).astype(bool)]
        pool = pool[(b.post_date - pool["pay_date"]).dt.days.between(0, DATE_WINDOW + 3)]
        found = None
        for k in (2, 3):
            for combo in itertools.combinations(pool.itertuples(), k):
                if abs(sum(p.amount for p in combo) - b.amount) < 0.005:
                    found = combo; break
            if found:
                break
        if found:
            take("4 Batch payment", [b.bank_id], [p.payment_id for p in found], f"{len(found)} invoices in one ACH batch")

    m = pd.DataFrame(matches)
    outstanding = ledger[ledger["payment_id"].isin(open_l)].assign(
        age_days=lambda d: (bank["post_date"].max() - d["pay_date"]).dt.days)
    unrecorded = bank[bank["bank_id"].isin(open_b)]
    return {"matches": m, "outstanding": outstanding, "unrecorded": unrecorded}


def score_against_key(result: dict, key: list[dict]) -> dict:
    truth = {(tuple(sorted(k["bank_ids"])), tuple(sorted(k["payment_ids"]))) for k in key if k["bank_ids"] and k["payment_ids"]}
    got = {(tuple(sorted(r.bank_ids.split(", "))), tuple(sorted(r.payment_ids.split(", ")))) for r in result["matches"].itertuples()}
    exp_out = {p for k in key if not k["bank_ids"] for p in k["payment_ids"]}
    exp_unrec = {b for k in key if not k["payment_ids"] for b in k["bank_ids"]}
    return {
        "true_matches": len(truth), "found": len(got), "correct": len(truth & got),
        "wrong": len(got - truth),
        "match_precision": len(truth & got) / len(got) if got else 1.0,
        "match_recall": len(truth & got) / len(truth),
        "outstanding_correct": set(result["outstanding"]["payment_id"]) == exp_out,
        "unrecorded_correct": set(result["unrecorded"]["bank_id"]) == exp_unrec,
    }
