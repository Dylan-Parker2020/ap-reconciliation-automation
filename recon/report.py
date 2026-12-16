"""Workbook, summary and before/after time model."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


def time_model(study: dict, n_bank: int, n_non_exact: int, n_exceptions: int, runtime_s: float) -> dict:
    m, a = study["manual"], study["automated"]
    manual = {
        "Export and format both files": m["export_and_format_files_min"],
        f"Tick off {n_bank:,} bank lines": n_bank * m["seconds_per_line_to_tick_exact_matches"] / 60,
        f"Investigate {n_non_exact} fees, batches and unmatched items": n_non_exact * m["minutes_per_non_exact_item_to_investigate"],
        "Write up and review": m["write_up_and_review_min"],
    }
    auto = {
        "Run the script (both files in, workbook out)": runtime_s / 60,
        f"Review {n_exceptions} true exceptions": n_exceptions * a["minutes_per_exception_to_review"],
        "Spot-check matches and sign off": a["spot_check_and_sign_off_min"],
    }
    before, after = sum(manual.values()), sum(auto.values())
    return {"manual_steps": manual, "automated_steps": auto, "before_hours": before / 60, "after_hours": after / 60,
            "hours_saved_per_run": (before - after) / 60, "hours_saved_per_year": (before - after) / 60 * study["runs_per_year"],
            "reduction": 1 - after / before}


def offline_memo(res: dict, t: dict) -> str:
    m = res["matches"]; out = res["outstanding"]; un = res["unrecorded"]
    fees = m[m["rule"].str.startswith("3")]["variance"].sum()
    stale = out[out["age_days"] > 20]
    lines = [
        "# November 2026 AP-to-bank reconciliation",
        "",
        f"- **{len(m):,} matches** covering {m['payment_ids'].str.count(',').add(1).sum():,} AP payments and {len(m):,} bank lines.",
        f"- **Wire fees:** ${fees:,.2f} across {int(m['rule'].str.startswith('3').sum())} wires; post to bank charges.",
        f"- **Outstanding payments:** {len(out)} (${out['amount'].sum():,.2f}); {len(stale)} are over 20 days old and need follow-up with the vendor.",
        f"- **Bank items not in the ledger:** {len(un)} (${un['amount'].sum():,.2f}). Record the fees; investigate anything labeled unknown.",
        f"- **Time:** about {t['after_hours']:.1f} hours of review instead of about {t['before_hours']:.1f} hours of manual matching (estimate, see time study).",
    ]
    return "\n".join(lines) + "\n"


def ai_memo(res: dict, t: dict) -> str:
    from .claude_client import ask_text

    m = res["matches"]
    ctx = {
        "match_counts_by_rule": m["rule"].value_counts().to_dict(),
        "wire_fees_total": round(float(m[m["rule"].str.startswith("3")]["variance"].sum()), 2),
        "outstanding_payments": res["outstanding"][["payment_id", "pay_date", "vendor", "method", "amount", "age_days"]].astype(str).to_dict("records"),
        "unrecorded_bank_items": res["unrecorded"].astype(str).to_dict("records"),
        "time_model_hours": {"before": round(t["before_hours"], 1), "after": round(t["after_hours"], 1)},
    }
    system = ("You are a senior accountant writing the month-end AP-to-bank reconciliation memo for the controller. "
              "Use only the data given. Group the open items by what action they need (record a journal entry, contact a vendor, "
              "investigate with the bank), name the largest items, and propose journal entries for bank fees. "
              "Markdown, a title and bullets, under 300 words.")
    return ask_text(system, json.dumps(ctx, indent=2, default=str))


def write(res: dict, t: dict, score: dict | None, out: Path, memo: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    m = res["matches"]
    with pd.ExcelWriter(out / "reconciliation.xlsx") as xw:
        summ = m.groupby("rule").agg(matches=("rule", "size"), bank_amount=("bank_amount", "sum"), variance=("variance", "sum")).reset_index()
        summ.to_excel(xw, sheet_name="Summary", index=False)
        m.to_excel(xw, sheet_name="Matched", index=False)
        res["outstanding"].to_excel(xw, sheet_name="Outstanding (ledger only)", index=False)
        res["unrecorded"].to_excel(xw, sheet_name="Unrecorded (bank only)", index=False)
    (out / "reconciliation_memo.md").write_text(memo)
    (out / "results.json").write_text(json.dumps({"time_model": t, "accuracy": score}, indent=2, default=str))
