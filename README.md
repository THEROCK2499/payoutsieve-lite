# `payoutsieve-lite`

[![License: MIT](https://img.shields.io/badge/License-MIT-emerald.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](pyproject.toml)
[![Dependencies: Zero](https://img.shields.io/badge/Dependencies-0%20(Stdlib%20Only)-brightgreen.svg)](pyproject.toml)
[![Privacy: 100% Offline](https://img.shields.io/badge/Privacy-100%25%20Local%20Offline-0f172a.svg)](#privacy--architecture)

**Zero-dependency Python CLI inspector for single-file Stripe, PayPal, Gumroad, Etsy & Shopify payout CSVs.**

`payoutsieve-lite` audits raw payment processor exports locally using exact `decimal.Decimal` arithmetic (`ROUND_HALF_UP`) — surfacing hidden platform/FX fees, unreturned processing fees on refunds, duplicate Transaction IDs from overlapping exports, and the exact gap between **1099-K Gross Revenue** and **Net Bank Deposits**.

---

## Quick Start

No `pip` third-party tree required — runs solely on the Python 3.10+ standard library:

```bash
# Install directly from repository
pip install .

# Inspect any payout CSV export
payoutsieve-lite examples/sample_stripe.csv

# Or run directly without installing
python -m payoutsieve_lite.cli examples/sample_stripe.csv --tax-rate 25
```

### Terminal Output Preview

```text
====================================================================
 PayoutSieve Lite v0.1.0 — Single-CSV Payout & Fee Audit
====================================================================
 File Inspected        : sample_stripe.csv
 Detected Platform     : STRIPE (USD)
 Rows Processed        : 7 settled / 10 total (1 non-settled, 1 transfers skipped)
--------------------------------------------------------------------
 Gross Sales (1099-K)  :          $785.00
 Hidden Fees Found     :          -$40.46  (5.15% effective cut)
 Refunds / Reversals   :          -$49.00
 Net Bank Payouts      :          $695.54
 Math Reconciliation   : EXACT MATCH (0.00 variance)
 Duplicate TxIDs       : 1 duplicate row(s) [$299.00 excluded from totals]
   -> Flagged IDs      : txn_103 (line 5, dup of line 4)
--------------------------------------------------------------------
 Est. Fee Tax Shield   :           $10.12  (at --tax-rate 25%)
 Total Gross->Net Gap  :           $89.46  (saves ~$22.37 vs paying tax on raw 1099-K gross)
====================================================================
 Disclaimer: Bookkeeping organization software — not certified CPA or legal tax advice.
 Need multi-file Stripe+PayPal+Gumroad+Etsy merge, 4-tab .xlsx P&L & PDF reports?
 -> PayoutSieve PRO (100% Offline App + Batch CLI): https://payoutsieve.pages.dev
```

---

## Why Bank Statements Cost Indie Makers Money at Tax Time (1099-K Gross vs. Bank Net)

Every January, solo developers, SaaS founders, digital creators, and e-commerce sellers hit the same accounting trap:

1. **Payment platforms report GROSS volume on Form 1099-K / annual summaries** — *before* deducting card processing fees (`2.9% + $0.30`), international card surcharges (`+1.5%`), currency conversion spreads (`+1%–2%`), billing/tax automation fees, affiliate cuts, or customer refunds.
2. **Your bank statement only shows NET batched payouts** — after all those fees and refunds were silently skimmed off the top.
3. **Two expensive mistakes happen when books aren't reconciled from raw CSVs:**
   - **Overpaying taxes on phantom income:** Reporting the 1099-K gross figure without itemizing every processor fee, platform fee, affiliate cut, and refund means paying ~20%–35% marginal tax on money that never touched your bank account. On `$50,000` in Gumroad/Stripe sales with a `6.5%` effective fee rate + `4%` refunds, `$5,250` never reached your bank — missing those deductions can cost **`$1,300+` in unnecessary tax**.
   - **Double-counting or audit mismatch:** Handing an accountant raw bank deposits that are `$5,250` lower than your 1099-K forms triggers discrepancy questions (or worse, overlapping monthly CSV exports accidentally duplicate high-value transactions).

`payoutsieve-lite` solves single-file inspection in 0.05 seconds on your local machine without uploading sensitive customer names, emails, or revenue numbers to any cloud SaaS.

---

## Supported CSV Exports

`payoutsieve-lite` auto-detects headers (and delimiters `,`, `;`, `\t` + UTF-8 BOM) across:

| Platform | Auto-Detected Export Formats | Nuances Handled Automatically |
| :--- | :--- | :--- |
| **Stripe** | Unified Payments CSV & Balance History CSV | Skips `payout` bank transfer rows and `Failed`/`Uncaptured` charges; captures `stripe_fee` billing rows & retained fees on refunds. |
| **PayPal** | Activity Download (`Completed` / `All Transactions`) | Filters out `General Withdrawal` / `Auto-sweep` bank transfers and `Pending`/`Denied` rows; normalizes negative fee columns. |
| **Gumroad** | Sales CSV Export | Aggregates `Gumroad Fee` + `Affiliate commission` + processor fees; reconciles full/partial `Refunded` flags. |
| **Etsy** | Monthly Statement CSV | Separates `Sale`, `Fee`, `Marketing`, `Shipping`, and `Refund` ledger lines while skipping `Deposit` rows. |
| **Shopify** | Shopify Payments Transactions CSV | Separates `charge`, `refund`, and `adjustment` rows by order/type without double-counting payouts. |
| **Generic CSV** | Any custom CSV with `amount`/`gross`, `fee`, `refund`, `net` | Heuristic column matching + European (`1.234,56`) & US (`$1,234.56` / `($49.00)`) money parser. |

---

## CLI Usage & Flags

```bash
payoutsieve-lite <csv_file> [options]
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--platform {auto,stripe,paypal,gumroad,etsy,shopify,generic}` | `auto` | Force a specific platform parser instead of header auto-detection. |
| `--tax-rate <0-100>` | `25` | Assumed marginal tax rate (%) to estimate the tax-shield value of found fees & refunds. |
| `--currency <CODE>` | Auto / `USD` | Override 3-letter ISO currency code (`USD`, `EUR`, `GBP`, `THB`, `CAD`, `AUD`, etc.). |
| `--keep-duplicates` | `False` | Keep duplicate Transaction ID rows inside financial totals instead of excluding them. |
| `--json` | `False` | Emit machine-readable JSON output for shell pipelines or CI scripts. |

### JSON Output Example (for scripts & automation)

```bash
payoutsieve-lite examples/sample_stripe.csv --json
```

---

## `payoutsieve-lite` (Free MIT) vs. `PayoutSieve PRO` ($19)

`payoutsieve-lite` is permanently free and MIT-licensed for single-CSV command-line audits. When you need to close your full year-end books across multiple platforms and hand clean deliverables to your CPA or tax software, check out **PayoutSieve PRO**:

| Capability | `payoutsieve-lite` (Open Source) | Free Web Scanner (`/scanner/`) | `PayoutSieve PRO` ($19 Early-Bird) |
| :--- | :---: | :---: | :---: |
| **License / Cost** | **Free (MIT)** | **Free (Browser)** | **$19 One-Time** (No subscription) |
| **100% Offline / Zero Cloud Upload** | Yes (Local Python) | Yes (`connect-src 'none'`) | **Yes (Offline App + `connect-src 'none'` + Batch CLI)** |
| **Exact Cent / `Decimal` Math** | Yes | Yes | **Yes** |
| **Single-CSV Fee & Duplicate Audit** | Yes | Yes | **Yes** |
| **Multi-File & Multi-Platform Merge** *(Stripe + PayPal + Gumroad + Etsy + Shopify + Bank Expenses)* | — | Preview totals only | **Unlimited CSV Merge & Cross-File Deduplication** |
| **4-Sheet Accountant `.xlsx` Workbook** *(Executive P&L, Monthly Breakdown, Platform Fee Audit, Normalized Ledger)* | — | — | **Included** |
| **QuickBooks Online & Xero Ready Journal CSVs** | — | — | **Included** |
| **Print-Ready Executive Summary PDF** | — | — | **Included** |
| **Expense CSV Categorization Rules** | — | — | **Included** |

- **Try the Free Instant Browser Scanner:** `https://payoutsieve.pages.dev/scanner/`
- **Get PayoutSieve PRO ($19 Year-End Early-Bird):** `https://payoutsieve.pages.dev`

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## Privacy & Architecture

- **Zero Telemetry, Zero Network Calls:** Inspect [`payoutsieve_lite/cli.py`](payoutsieve_lite/cli.py) — neither `urllib`, `http`, `socket`, nor any third-party package is imported anywhere.
- **Exact Fixed-Point Math:** IEEE-754 floating-point numbers (`0.1 + 0.2 == 0.30000000000000004`) never touch monetary totals. Every cell is parsed directly into `decimal.Decimal` and quantized to `0.01` with `ROUND_HALF_UP`.

## Disclaimer

`payoutsieve-lite` and `PayoutSieve PRO` are **bookkeeping organization software tools — not certified CPA, accounting, or legal tax advice**. Always verify final tax filings and deductibility rules for your jurisdiction with a qualified tax professional.

## License

Released under the [MIT License](LICENSE).
