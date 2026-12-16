"""Simulate one month of AP disbursements and the matching bank statement export,
with the mess that makes manual reconciliation slow: name variations, timing lags,
wire fees, batched ACH payments, outstanding checks and unrecorded bank items."""
from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 5
DATA = Path(__file__).parent / "data"
MONTH_START = date(2026, 11, 1)
SUFFIXES = ["Inc", "LLC", "Co", "Corp", "Company", "Group"]
WORDS = ["Acme", "Summit", "Harbor", "Pioneer", "Granite", "Blue Ridge", "Keystone", "Lakeside", "Redwood", "Atlas",
         "Beacon", "Cardinal", "Evergreen", "Frontier", "Liberty", "Meridian", "Northstar", "Oakmont", "Prairie", "Silverline"]
TRADES = ["Supply", "Logistics", "Office Products", "Facilities", "Consulting", "Electric", "Printing", "Staffing", "Software", "Janitorial"]


def bank_name(vendor: str, rng: random.Random) -> str:
    """How the bank shows a payee: upper case, abbreviated, truncated, prefixed."""
    v = vendor.upper().replace("COMPANY", "CO").replace("CONSULTING", "CONSLTG").replace("LOGISTICS", "LOGISTCS")
    v = v.replace(",", "").replace(".", "")
    style = rng.random()
    if style < 0.3:
        return v[:18]
    if style < 0.6:
        return f"ACH PMT {v}"[:24]
    return v


def build(seed: int = SEED):
    rng = random.Random(seed)
    vendors = sorted({f"{rng.choice(WORDS)} {rng.choice(TRADES)} {rng.choice(SUFFIXES)}" for _ in range(160)})
    ledger, bank, key = [], [], []
    bid = 0

    def add_bank(d, desc, amt, ref=""):
        nonlocal bid
        bid += 1
        bank.append({"bank_id": f"B{bid:05d}", "post_date": d.isoformat(), "description": desc, "amount": round(amt, 2), "check_no": ref})
        return f"B{bid:05d}"

    for i in range(1, 1201):
        v = rng.choice(vendors)
        method = rng.choices(["ACH", "CHECK", "WIRE"], [0.62, 0.30, 0.08])[0]
        amt = round(rng.lognormvariate(7.4, 1.0), 2) if method != "WIRE" else round(rng.uniform(15_000, 180_000), 2)
        pay_date = MONTH_START + timedelta(days=rng.randrange(0, 27))
        lid = f"P{i:05d}"
        check_no = str(50000 + i) if method == "CHECK" else ""
        ledger.append({"payment_id": lid, "pay_date": pay_date.isoformat(), "vendor": v, "method": method, "amount": amt, "check_no": check_no})

    # group some ACH payments to the same vendor into one bank batch line
    by_vendor = {}
    for p in ledger:
        if p["method"] == "ACH":
            by_vendor.setdefault(p["vendor"], []).append(p)
    batched = set()
    for v, ps in by_vendor.items():
        if len(ps) >= 2 and rng.random() < 0.25 and len(batched) < 60:
            grp = ps[:rng.choice([2, 3])] if len(ps) >= 3 else ps[:2]
            run = date.fromisoformat(grp[0]["pay_date"])  # one payment run releases them together
            for p in grp:
                p["pay_date"] = run.isoformat()
            d = run + timedelta(days=1)
            bidx = add_bank(d, bank_name(v, rng), sum(p["amount"] for p in grp))
            key.append({"bank_ids": [bidx], "payment_ids": [p["payment_id"] for p in grp], "type": "batch"})
            batched.update(p["payment_id"] for p in grp)

    for p in ledger:
        if p["payment_id"] in batched:
            continue
        d = date.fromisoformat(p["pay_date"])
        if p["method"] == "CHECK":
            if rng.random() < 0.12:  # not yet cashed: outstanding
                key.append({"bank_ids": [], "payment_ids": [p["payment_id"]], "type": "outstanding"}); continue
            bidx = add_bank(d + timedelta(days=rng.randrange(3, 12)), f"CHECK {p['check_no']}", p["amount"], p["check_no"])
            key.append({"bank_ids": [bidx], "payment_ids": [p["payment_id"]], "type": "check"})
        elif p["method"] == "WIRE":
            fee = rng.choice([0, 0, 15, 25, 35])
            bidx = add_bank(d + timedelta(days=rng.randrange(0, 2)), f"WIRE OUT {p['vendor'].upper().replace(',', '')[:22]}", p["amount"] + fee)
            key.append({"bank_ids": [bidx], "payment_ids": [p["payment_id"]], "type": "wire_fee" if fee else "exact"})
        else:
            if rng.random() < 0.02:  # ACH returned / not yet settled
                key.append({"bank_ids": [], "payment_ids": [p["payment_id"]], "type": "outstanding"}); continue
            bidx = add_bank(d + timedelta(days=rng.randrange(0, 4)), bank_name(p["vendor"], rng), p["amount"])
            key.append({"bank_ids": [bidx], "payment_ids": [p["payment_id"]], "type": "exact"})

    for _ in range(9):  # bank activity with no ledger entry
        d = MONTH_START + timedelta(days=rng.randrange(0, 29))
        desc, amt = rng.choice([("SERVICE CHARGE", rng.uniform(40, 220)), ("ACH RETURN FEE", 25.0),
                                ("POSITIVE PAY FEE", rng.uniform(80, 150)), ("UNKNOWN DEBIT 77812", rng.uniform(300, 4000))])
        bidx = add_bank(d, desc, amt)
        key.append({"bank_ids": [bidx], "payment_ids": [], "type": "unrecorded"})

    rng.shuffle(bank)
    return ledger, bank, key


if __name__ == "__main__":
    ledger, bank, key = build()
    DATA.mkdir(exist_ok=True)
    for name, rows in [("ap_payments.csv", ledger), ("bank_statement.csv", bank)]:
        with open(DATA / name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    (DATA / "answer_key.json").write_text(json.dumps(key, indent=1))
    from collections import Counter
    print(f"{len(ledger)} AP payments, {len(bank)} bank lines;", dict(Counter(k['type'] for k in key)))
