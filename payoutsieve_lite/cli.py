"""Command-line interface and core CSV inspector for payoutsieve-lite.

Zero external dependencies. Uses exact decimal.Decimal arithmetic (ROUND_HALF_UP)
to audit Gross Sales, Hidden Platform/Processor Fees, Refunds, Net Payouts,
Duplicate Transaction IDs, and Estimated Tax Deduction Value from single-file
payout CSV exports (Stripe, PayPal, Gumroad, Etsy, Shopify, or Generic CSV).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable, Sequence

from . import __version__

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

STOREFRONT_URL = "https://payoutsieve.pages.dev"

CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "THB": "฿",
    "CAD": "CA$",
    "AUD": "A$",
    "JPY": "¥",
    "SGD": "S$",
}

NON_SETTLED_STATUSES = {
    "failed",
    "canceled",
    "cancelled",
    "declined",
    "denied",
    "voided",
    "expired",
    "uncaptured",
    "pending",
    "in_transit",
    "requires_payment_method",
    "requires_action",
    "requires_confirmation",
}

BANK_TRANSFER_TYPES = {
    "payout",
    "transfer",
    "deposit",
    "withdrawal",
    "general withdrawal",
    "user initiated withdrawal",
    "auto-sweep",
    "bank deposit to pp account",
}


@dataclass
class DuplicateRecord:
    tx_id: str
    line_number: int
    first_seen_line: int
    gross_amount: Decimal


@dataclass
class AuditReport:
    file_path: str
    platform: str
    currency: str
    total_rows_read: int = 0
    settled_rows_counted: int = 0
    skipped_non_settled: int = 0
    skipped_bank_transfers: int = 0
    gross_sales: Decimal = ZERO
    hidden_fees: Decimal = ZERO
    refunds: Decimal = ZERO
    reported_net: Decimal = ZERO
    computed_net: Decimal = ZERO
    reconciliation_delta: Decimal = ZERO
    effective_fee_pct: Decimal = ZERO
    tax_rate_pct: Decimal = Decimal("25.0")
    fee_tax_shield: Decimal = ZERO
    total_deductible_offsets: Decimal = ZERO
    total_offset_tax_shield: Decimal = ZERO
    duplicates_excluded: bool = True
    duplicate_records: list[DuplicateRecord] = field(default_factory=list)
    duplicate_gross_total: Decimal = ZERO

    def finalize(self) -> None:
        self.gross_sales = quantize_cent(self.gross_sales)
        self.hidden_fees = quantize_cent(self.hidden_fees)
        self.refunds = quantize_cent(self.refunds)
        self.reported_net = quantize_cent(self.reported_net)
        self.computed_net = quantize_cent(
            self.gross_sales - self.hidden_fees - self.refunds
        )
        self.reconciliation_delta = quantize_cent(
            self.reported_net - self.computed_net
        )
        if self.gross_sales > ZERO:
            self.effective_fee_pct = (
                (self.hidden_fees / self.gross_sales) * Decimal("100")
            ).quantize(CENT, rounding=ROUND_HALF_UP)
        else:
            self.effective_fee_pct = ZERO

        rate_fraction = self.tax_rate_pct / Decimal("100")
        self.fee_tax_shield = quantize_cent(self.hidden_fees * rate_fraction)
        self.total_deductible_offsets = quantize_cent(
            self.hidden_fees + self.refunds
        )
        self.total_offset_tax_shield = quantize_cent(
            self.total_deductible_offsets * rate_fraction
        )
        self.duplicate_gross_total = quantize_cent(self.duplicate_gross_total)

    def to_dict(self) -> dict[str, object]:
        return {
            "tool": f"payoutsieve-lite v{__version__}",
            "file_path": self.file_path,
            "platform": self.platform,
            "currency": self.currency,
            "rows": {
                "total_read": self.total_rows_read,
                "settled_counted": self.settled_rows_counted,
                "duplicates_found": len(self.duplicate_records),
                "duplicates_excluded_from_totals": self.duplicates_excluded,
                "skipped_non_settled": self.skipped_non_settled,
                "skipped_bank_transfers": self.skipped_bank_transfers,
            },
            "totals": {
                "gross_sales": str(self.gross_sales),
                "hidden_fees": str(self.hidden_fees),
                "effective_fee_rate_pct": str(self.effective_fee_pct),
                "refunds": str(self.refunds),
                "reported_net_payouts": str(self.reported_net),
                "computed_net_payouts": str(self.computed_net),
                "reconciliation_delta": str(self.reconciliation_delta),
            },
            "tax_deduction_estimate": {
                "assumed_marginal_tax_rate_pct": str(self.tax_rate_pct),
                "hidden_fees_tax_savings": str(self.fee_tax_shield),
                "total_offsets_fees_plus_refunds": str(
                    self.total_deductible_offsets
                ),
                "total_offsets_tax_savings": str(self.total_offset_tax_shield),
            },
            "duplicates": [
                {
                    "tx_id": d.tx_id,
                    "line_number": d.line_number,
                    "first_seen_line": d.first_seen_line,
                    "gross_amount": str(quantize_cent(d.gross_amount)),
                }
                for d in self.duplicate_records
            ],
            "disclaimer": (
                "Bookkeeping organization software — not certified CPA or legal tax advice."
            ),
        }


def quantize_cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def normalize_header(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", name.strip().lower())
    return cleaned.strip("_")


def parse_money(raw: str | None) -> Decimal:
    """Parse currency strings into exact Decimal values without float drift."""
    if raw is None:
        return ZERO
    text = raw.strip()
    if not text or text in {"-", "--", "N/A", "n/a", "null", "None"}:
        return ZERO

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    if text.startswith("-"):
        negative = not negative
        text = text[1:].strip()
    elif text.startswith("+"):
        text = text[1:].strip()

    # Strip currency symbols, letters, and whitespace while keeping digits, ',', '.', '-'
    cleaned = re.sub(r"[^0-9,.\-]", "", text)
    if not cleaned:
        return ZERO

    if cleaned.startswith("-"):
        negative = not negative
        cleaned = cleaned[1:]

    # Handle European decimal comma vs thousands separator
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            # e.g. 1.234,56 -> 1234.56
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            # e.g. 1,234.56 -> 1234.56
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) in {1, 2}:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")

    try:
        val = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Cannot parse monetary value: {raw!r}") from exc

    return -val if negative else val


def detect_platform(headers: Sequence[str]) -> str:
    norm = {normalize_header(h) for h in headers}

    if "gumroad_fee" in norm or ("purchase_id" in norm and "net_total" in norm):
        return "gumroad"
    if "fees_taxes" in norm and {"type", "amount", "net"}.issubset(norm):
        return "etsy"
    if "balance_impact" in norm or (
        {"transaction_id", "gross", "fee", "net", "timezone"}.issubset(norm)
    ):
        return "paypal"
    if (
        {"payout_id", "payout_status", "order", "fee", "net"}.issubset(norm)
        or ("card_brand" in norm and "payout_date" in norm)
        or ({"financial_status", "name"}.issubset(norm) and ("subtotal" in norm or "total" in norm))
    ):
        return "shopify"
    if (
        "balance_transaction_id" in norm
        or "amount_refunded" in norm
        or "converted_amount" in norm
        or ({"id", "amount", "fee", "net"}.issubset(norm))
    ):
        return "stripe"
    return "generic"


def first_present(
    row: dict[str, str], candidates: Iterable[str]
) -> str | None:
    for key in candidates:
        if key in row and row[key] is not None and row[key].strip() != "":
            return row[key].strip()
    return None


def detect_currency(
    row: dict[str, str], fallback: str = "USD"
) -> str:
    raw = first_present(
        row, ("currency", "converted_currency", "settlement_currency")
    )
    if raw:
        return raw.upper()[:3]
    return fallback.upper()


def inspect_csv(
    csv_path: Path,
    platform_override: str = "auto",
    tax_rate: Decimal = Decimal("25.0"),
    currency_override: str | None = None,
    keep_duplicates: bool = False,
) -> AuditReport:
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        sample = handle.read(4096)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel

        reader = csv.DictReader(handle, dialect=dialect)
        if not reader.fieldnames:
            raise ValueError(f"CSV file has no header row: {csv_path}")

        raw_headers = [h for h in reader.fieldnames if h is not None]
        platform = (
            detect_platform(raw_headers)
            if platform_override == "auto"
            else platform_override.lower()
        )

        report = AuditReport(
            file_path=str(csv_path),
            platform=platform,
            currency=(currency_override or "USD").upper(),
            tax_rate_pct=tax_rate,
            duplicates_excluded=not keep_duplicates,
        )

        seen_tx_ids: dict[str, int] = {}
        currency_locked = currency_override is not None

        for line_idx, raw_row in enumerate(reader, start=2):
            if not raw_row or all(
                (v is None or not str(v).strip()) for v in raw_row.values()
            ):
                continue

            report.total_rows_read += 1
            row = {
                normalize_header(k): (v.strip() if isinstance(v, str) else "")
                for k, v in raw_row.items()
                if k is not None
            }

            if not currency_locked:
                detected_curr = detect_currency(row, fallback=report.currency)
                if detected_curr:
                    report.currency = detected_curr
                    currency_locked = True

            row_type = (
                first_present(row, ("type", "transaction_type", "event_type"))
                or ""
            ).lower()
            status = (
                first_present(
                    row, ("status", "payment_status", "state", "financial_status")
                )
                or ""
            ).lower()

            if platform == "shopify" and "financial_status" in row and not status:
                # Multi-line item continuation row in Shopify Orders Export CSV
                report.skipped_non_settled += 1
                continue

            if row_type in BANK_TRANSFER_TYPES:
                report.skipped_bank_transfers += 1
                continue

            if status in NON_SETTLED_STATUSES or status in {"authorized", "unpaid"}:
                report.skipped_non_settled += 1
                continue

            tx_id = first_present(
                row,
                (
                    "balance_transaction_id",
                    "transaction_id",
                    "id",
                    "purchase_id",
                    "order_number",
                    "name",
                    "tx_id",
                    "reference_id",
                ),
            )

            gross_delta, fee_delta, refund_delta, net_delta = _extract_row_math(
                platform, row, row_type
            )

            if tx_id:
                dedup_key = f"{tx_id}::{row_type}" if row_type and platform in {"shopify", "etsy"} else tx_id
                if dedup_key in seen_tx_ids:
                    dup_gross = gross_delta if gross_delta > ZERO else refund_delta
                    report.duplicate_records.append(
                        DuplicateRecord(
                            tx_id=tx_id,
                            line_number=line_idx,
                            first_seen_line=seen_tx_ids[dedup_key],
                            gross_amount=dup_gross,
                        )
                    )
                    report.duplicate_gross_total += dup_gross
                    if not keep_duplicates:
                        continue
                else:
                    seen_tx_ids[dedup_key] = line_idx

            report.settled_rows_counted += 1
            report.gross_sales += gross_delta
            report.hidden_fees += fee_delta
            report.refunds += refund_delta
            report.reported_net += net_delta

    report.finalize()
    return report


def _extract_row_math(
    platform: str, row: dict[str, str], row_type: str
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return (gross_sales_delta, hidden_fees_delta, refunds_delta, net_delta)."""
    if platform == "gumroad":
        gross = parse_money(
            first_present(row, ("subtotal", "gross", "price", "amount"))
        )
        gumroad_fee = abs(
            parse_money(first_present(row, ("gumroad_fee", "fee", "fees")))
        )
        affiliate_fee = abs(
            parse_money(first_present(row, ("affiliate_commission",)))
        )
        processor_fee = abs(
            parse_money(first_present(row, ("processor_fee", "stripe_fee")))
        )
        fees = gumroad_fee + affiliate_fee + processor_fee

        refund_col = abs(
            parse_money(
                first_present(
                    row,
                    (
                        "partially_refunded_amount",
                        "refunded_amount",
                        "amount_refunded",
                        "refund",
                    ),
                )
            )
        )
        refund_flag = (first_present(row, ("refunded",)) or "").lower() in {
            "true",
            "1",
            "yes",
        }
        refunds = gross if (refund_flag and refund_col == ZERO) else refund_col

        net_raw = first_present(row, ("net_total", "net", "payout"))
        if net_raw is not None:
            net = parse_money(net_raw)
            # If full refund flag is true and Net Total wasn't zeroed in export
            if refund_flag and net > ZERO and net == (gross - fees):
                net = net - refunds
        else:
            net = gross - fees - refunds
        return gross, fees, refunds, net

    if platform == "etsy":
        amount = parse_money(first_present(row, ("amount", "gross")))
        fees_taxes = parse_money(first_present(row, ("fees_taxes", "fee", "fees")))
        net_raw = first_present(row, ("net",))
        net = parse_money(net_raw) if net_raw is not None else (amount + fees_taxes)

        if row_type == "refund" or (row_type == "sale" and amount < ZERO):
            refunds = abs(amount)
            # Positive fees_taxes on a refund means Etsy credited the fee back
            fees = -fees_taxes if fees_taxes > ZERO else abs(fees_taxes)
            return ZERO, fees, refunds, net

        if row_type in {"fee", "marketing", "shipping", "tax", "vat"} or amount == ZERO:
            cost = abs(fees_taxes) if fees_taxes != ZERO else abs(amount)
            return ZERO, cost, ZERO, net

        gross = amount if amount > ZERO else ZERO
        fees = abs(fees_taxes)
        return gross, fees, ZERO, net

    if platform == "paypal":
        gross_raw = parse_money(first_present(row, ("gross", "amount")))
        fee_raw = parse_money(first_present(row, ("fee", "fees")))
        net_raw = first_present(row, ("net",))

        if "refund" in row_type or "reversal" in row_type or gross_raw < ZERO:
            refunds = abs(gross_raw)
            fees = -fee_raw if fee_raw > ZERO else abs(fee_raw)
            net = (
                parse_money(net_raw)
                if net_raw is not None
                else -(refunds + fees)
            )
            return ZERO, fees, refunds, net

        gross = gross_raw
        fees = abs(fee_raw)
        net = parse_money(net_raw) if net_raw is not None else (gross - fees)
        return gross, fees, ZERO, net

    # Stripe, Shopify, and Generic CSV
    amount = parse_money(
        first_present(
            row,
            (
                "converted_amount",
                "amount",
                "gross",
                "gross_sales",
                "subtotal",
                "total",
            ),
        )
    )
    fee_raw = parse_money(
        first_present(
            row,
            (
                "fee",
                "fees",
                "processing_fee",
                "platform_fee",
                "stripe_fee",
                "commission",
            ),
        )
    )
    refund_col = abs(
        parse_money(
            first_present(
                row,
                (
                    "converted_amount_refunded",
                    "amount_refunded",
                    "refunded_amount",
                    "refund",
                    "refunds",
                ),
            )
        )
    )
    net_str = first_present(row, ("net", "net_amount", "net_payout", "payout"))

    is_refund_row = (
        row_type in {"refund", "chargeback", "dispute", "payment_refund"}
        or amount < ZERO
    )
    if is_refund_row:
        refunds = abs(amount) if amount != ZERO else refund_col
        # In Stripe/Shopify balance exports, negative Fee on a refund row is a fee credit
        fees = fee_raw if fee_raw < ZERO else abs(fee_raw)
        if net_str is not None:
            net = parse_money(net_str)
        else:
            net = -refunds - fees
        return ZERO, fees, refunds, net

    if row_type in {"stripe_fee", "adjustment", "fee", "application_fee"} and amount == ZERO:
        fees = abs(fee_raw)
        net = parse_money(net_str) if net_str is not None else -fees
        return ZERO, fees, ZERO, net

    gross = amount
    fees = abs(fee_raw)
    refunds = refund_col

    if net_str is not None:
        parsed_net = parse_money(net_str)
        # Stripe Payments export often sets Net = Amount - Fee without subtracting Amount Refunded
        if refunds > ZERO and quantize_cent(parsed_net) == quantize_cent(gross - fees):
            net = parsed_net - refunds
        else:
            net = parsed_net
    else:
        net = gross - fees - refunds

    return gross, fees, refunds, net


def format_money(amount: Decimal, currency: str) -> str:
    symbol = CURRENCY_SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    q = quantize_cent(amount)
    sign = "-" if q < ZERO else ""
    return f"{sign}{symbol}{abs(q):,.2f}"


def render_terminal_report(report: AuditReport) -> str:
    c = report.currency
    dup_count = len(report.duplicate_records)
    if dup_count == 0:
        dup_status = "0 duplicates found (Clean)"
    else:
        action = "excluded from totals" if report.duplicates_excluded else "kept in totals"
        dup_status = (
            f"{dup_count} duplicate row(s) [{format_money(report.duplicate_gross_total, c)} {action}]"
        )

    if report.reconciliation_delta == ZERO:
        recon_line = "EXACT MATCH (0.00 variance)"
    else:
        recon_line = (
            f"{format_money(report.reconciliation_delta, c)} variance "
            "(check FX/reserve/tax-withheld columns)"
        )

    lines = [
        "=" * 68,
        f" PayoutSieve Lite v{__version__} — Single-CSV Payout & Fee Audit",
        "=" * 68,
        f" File Inspected        : {Path(report.file_path).name}",
        f" Detected Platform     : {report.platform.upper()} ({c})",
        f" Rows Processed        : {report.settled_rows_counted} settled / {report.total_rows_read} total"
        + (
            f" ({report.skipped_non_settled} non-settled, {report.skipped_bank_transfers} transfers skipped)"
            if (report.skipped_non_settled or report.skipped_bank_transfers)
            else ""
        ),
        "-" * 68,
        f" Gross Sales (1099-K)  : {format_money(report.gross_sales, c):>16}",
        f" Hidden Fees Found     : {format_money(-report.hidden_fees, c):>16}  ({report.effective_fee_pct}% effective cut)",
        f" Refunds / Reversals   : {format_money(-report.refunds, c):>16}",
        f" Net Bank Payouts      : {format_money(report.reported_net, c):>16}",
        f" Math Reconciliation   : {recon_line}",
        f" Duplicate TxIDs       : {dup_status}",
    ]

    if dup_count > 0:
        preview = ", ".join(
            f"{d.tx_id} (line {d.line_number}, dup of line {d.first_seen_line})"
            for d in report.duplicate_records[:3]
        )
        more = f" +{dup_count - 3} more" if dup_count > 3 else ""
        lines.append(f"   -> Flagged IDs      : {preview}{more}")

    lines.extend(
        [
            "-" * 68,
            f" Est. Fee Tax Shield   : {format_money(report.fee_tax_shield, c):>16}  (at --tax-rate {report.tax_rate_pct}%)",
            f" Total Gross->Net Gap  : {format_money(report.total_deductible_offsets, c):>16}  "
            f"(saves ~{format_money(report.total_offset_tax_shield, c)} vs paying tax on raw 1099-K gross)",
            "=" * 68,
            " Disclaimer: Bookkeeping organization software — not certified CPA or legal tax advice.",
            " Need multi-file Stripe+PayPal+Gumroad+Etsy merge, 4-tab .xlsx P&L & PDF reports?",
            f" -> PayoutSieve PRO (100% Offline App + Batch CLI): {STOREFRONT_URL}",
        ]
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="payoutsieve-lite",
        description=(
            "Zero-dependency CLI inspector for single-file Stripe, PayPal, Gumroad, "
            "Etsy & Shopify payout CSVs using exact Decimal math."
        ),
    )
    parser.add_argument(
        "csv_file",
        type=Path,
        help="Path to a payout/transaction CSV file to inspect.",
    )
    parser.add_argument(
        "--platform",
        choices=["auto", "stripe", "paypal", "gumroad", "etsy", "shopify", "generic"],
        default="auto",
        help="Override automatic platform format detection (default: auto).",
    )
    parser.add_argument(
        "--tax-rate",
        type=Decimal,
        default=Decimal("25"),
        help="Estimated marginal tax rate percentage for deduction value preview (default: 25).",
    )
    parser.add_argument(
        "--currency",
        default=None,
        help="Override 3-letter currency code (e.g. USD, EUR, GBP, THB).",
    )
    parser.add_argument(
        "--keep-duplicates",
        action="store_true",
        help="Include duplicate Transaction ID rows in financial totals instead of excluding them.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output structured JSON report instead of formatted terminal table.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.tax_rate < ZERO or args.tax_rate > Decimal("100"):
        print("Error: --tax-rate must be between 0 and 100.", file=sys.stderr)
        return 2

    try:
        report = inspect_csv(
            csv_path=args.csv_file,
            platform_override=args.platform,
            tax_rate=args.tax_rate,
            currency_override=args.currency,
            keep_duplicates=args.keep_duplicates,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_terminal_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
