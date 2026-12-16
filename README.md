# Case Study: Automating the Monthly AP-to-Bank Reconciliation

**Problem.** Each month AP matches every vendor payment in the ledger to the bank statement. The bank shows "ACH PMT BLUE RIDGE CONSLTG" where the ledger says "Blue Ridge Consulting Co", wires post with a fee added, three invoices clear as one ACH batch, and checks clear weeks later. Doing it with VLOOKUPs and highlighters takes most of a working day.

**What I built.** A matching engine that runs four passes, strictest first: check number, then amount + date window + fuzzy payee name, then wires with bank fees, then batch payments (one bank line equal to 2 or 3 invoices). Each match records the rule that made it. What's left is the real exception list: outstanding payments and bank items not in the ledger. Output is a reconciliation workbook and a month-end memo, which Claude can write with `--ai`.

**Result.** **Before: about 7.7 hours a month. After: about 1.6 hours, 79% less, around 73 hours a year.** The script itself runs in **1.2 seconds** on 1,200 payments and 1,114 bank lines, and matched **1,105 of 1,105 pairs correctly with 0 false matches**, including 45 wires with fees and 26 batch payments. The reviewer only looks at the 68 true exceptions.

---

## Before and after

| Before (manual, estimated) | Hours | After (automated) | Hours |
|---|---|---|---|
| Export and format both files | 0.5 | Run the script | < 0.01 |
| Tick off 1,114 bank lines (~6 s each) | 1.9 | Review 68 true exceptions (~1 min each) | 1.1 |
| Investigate 139 fees, batches and unmatched items (~2 min each) | 4.6 | Spot-check matches and sign off | 0.5 |
| Write up and review | 0.75 | | |
| **Total** | **7.7** | **Total** | **1.6** |

The manual times are **estimates**, kept in [`data/time_study.json`](data/time_study.json). Swap in your own stopwatch timings and the table recalculates (`output/results.json`). The match counts and runtime are **measured**.

## Quick start

```bash
pip install -r requirements.txt
python run_recon.py              # -> output/reconciliation.xlsx, reconciliation_memo.md
python run_recon.py --ai         # Claude drafts the memo (ant auth login or ANTHROPIC_API_KEY)
python -m pytest -q              # 4 tests
```

## Matching rules (`recon/matcher.py`)

| Pass | Rule | Why it is safe |
|---|---|---|
| 1 | Check number + exact amount | Unique identifier |
| 2 | Exact amount, bank date 0 to 4 days after payment, payee similarity >= 0.55 | Best-scoring pair first, one-to-one |
| 3 | Wire where bank = ledger + $5 to $50, same payee | Only if exactly one candidate; the fee is reported for a journal entry |
| 4 | One bank line = sum of 2 or 3 ACH payments to the same payee within 7 days | Exact-cent subset match |

Payee names are normalized (case, punctuation, "INC/LLC/CO", "ACH PMT", bank abbreviations such as CONSLTG) before comparison, and truncated bank descriptions count as matches.

## What I'd do next

Read the bank file straight from a BAI2/CSV feed, post wire fees as a journal entry automatically, and track outstanding checks from month to month for stale-dating and escheatment.

All data is synthetic (`generate_data.py` also writes the answer key used by the tests).
