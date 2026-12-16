import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from recon.matcher import name_sim, norm_name, reconcile  # noqa: E402
import run_recon  # noqa: E402


def test_name_normalisation():
    assert norm_name("ACH PMT BLUE RIDGE CONSLTG CO") == "BLUE RIDGE CONSULTING"
    assert name_sim("Liberty Logistics Group", "LIBERTY LOGISTCS G") >= 0.9
    assert name_sim("Acme Supply Inc", "ZENITH PRINTING LLC") < 0.55


def _frames(ledger_rows, bank_rows):
    l = pd.DataFrame(ledger_rows, columns=["payment_id", "pay_date", "vendor", "method", "amount", "check_no"])
    b = pd.DataFrame(bank_rows, columns=["bank_id", "post_date", "description", "amount", "check_no"])
    return l.fillna(""), b.fillna("")


def test_each_pass_on_small_example():
    l, b = _frames(
        [["P1", "2026-11-02", "Acme Supply Inc", "CHECK", 500.00, "50001"],
         ["P2", "2026-11-03", "Summit Printing LLC", "ACH", 1200.00, ""],
         ["P3", "2026-11-04", "Harbor Electric Co", "WIRE", 20000.00, ""],
         ["P4", "2026-11-05", "Atlas Staffing Corp", "ACH", 300.00, ""],
         ["P5", "2026-11-05", "Atlas Staffing Corp", "ACH", 450.00, ""],
         ["P6", "2026-11-06", "Beacon Software Inc", "CHECK", 99.00, "50002"]],
        [["B1", "2026-11-10", "CHECK 50001", 500.00, "50001"],
         ["B2", "2026-11-04", "ACH PMT SUMMIT PRINTING", 1200.00, ""],
         ["B3", "2026-11-04", "WIRE OUT HARBOR ELECTRIC CO", 20025.00, ""],
         ["B4", "2026-11-06", "ATLAS STAFFING CORP", 750.00, ""],
         ["B5", "2026-11-07", "SERVICE CHARGE", 45.00, ""]],
    )
    r = reconcile(l, b)
    rules = dict(zip(r["matches"]["bank_ids"], r["matches"]["rule"].str[0]))
    assert rules == {"B1": "1", "B2": "2", "B3": "3", "B4": "4"}
    assert list(r["outstanding"]["payment_id"]) == ["P6"]
    assert list(r["unrecorded"]["bank_id"]) == ["B5"]
    fee = r["matches"].set_index("bank_ids").loc["B3", "variance"]
    assert fee == 25.0


def test_same_amount_different_vendor_is_not_matched():
    l, b = _frames([["P1", "2026-11-02", "Acme Supply Inc", "ACH", 100.0, ""]],
                   [["B1", "2026-11-03", "ZENITH PRINTING LLC", 100.0, ""]])
    r = reconcile(l, b)
    assert r["matches"].empty


def test_full_month_against_answer_key(tmp_path):
    out = run_recon.main(["--out", str(tmp_path)])
    s = out["score"]
    assert s["wrong"] == 0 and s["match_recall"] == 1.0
    assert s["outstanding_correct"] and s["unrecorded_correct"]
    assert (tmp_path / "reconciliation.xlsx").exists()
    assert out["time"]["reduction"] > 0.5
