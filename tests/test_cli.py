"""Unit tests for payoutsieve-lite exact Decimal inspection across platforms."""

from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from payoutsieve_lite.cli import inspect_csv, main, parse_money


class PayoutSieveLiteTests(unittest.TestCase):
    def test_parse_money_formats(self) -> None:
        self.assertEqual(parse_money("$1,234.56"), Decimal("1234.56"))
        self.assertEqual(parse_money("($49.00)"), Decimal("-49.00"))
        self.assertEqual(parse_money("-€12,50"), Decimal("-12.50"))
        self.assertEqual(parse_money("1.234,56"), Decimal("1234.56"))
        self.assertEqual(parse_money(""), Decimal("0.00"))

    def test_sample_stripe_exact_math(self) -> None:
        sample = (
            Path(__file__).resolve().parent.parent
            / "examples"
            / "sample_stripe.csv"
        )
        report = inspect_csv(sample, tax_rate=Decimal("25"))
        self.assertEqual(report.platform, "stripe")
        self.assertEqual(report.currency, "USD")
        self.assertEqual(report.total_rows_read, 10)
        self.assertEqual(report.settled_rows_counted, 7)
        self.assertEqual(report.skipped_bank_transfers, 1)
        self.assertEqual(report.skipped_non_settled, 1)
        self.assertEqual(len(report.duplicate_records), 1)
        self.assertEqual(report.duplicate_records[0].tx_id, "txn_103")
        self.assertEqual(report.gross_sales, Decimal("785.00"))
        self.assertEqual(report.hidden_fees, Decimal("40.46"))
        self.assertEqual(report.refunds, Decimal("49.00"))
        self.assertEqual(report.reported_net, Decimal("695.54"))
        self.assertEqual(report.reconciliation_delta, Decimal("0.00"))
        self.assertEqual(report.fee_tax_shield, Decimal("10.12"))
        self.assertEqual(report.total_deductible_offsets, Decimal("89.46"))
        self.assertEqual(report.total_offset_tax_shield, Decimal("22.37"))

    def test_gumroad_and_paypal_detection(self) -> None:
        gumroad_csv = (
            "Purchase ID,Purchase Date,Subtotal,Gumroad Fee,Affiliate commission,Net Total,Refunded\n"
            "GR-001,2026-12-01,50.00,5.00,10.00,35.00,false\n"
            "GR-002,2026-12-02,20.00,2.00,0.00,18.00,true\n"
        )
        paypal_csv = (
            "Date,Time,TimeZone,Name,Type,Status,Currency,Gross,Fee,Net,Transaction ID,Balance Impact\n"
            "12/01/2026,10:00:00,PST,Buyer A,Express Checkout Payment,Completed,USD,100.00,-3.98,96.02,PP-1,Credit\n"
            "12/02/2026,11:00:00,PST,Bank,General Withdrawal,Completed,USD,-96.02,0.00,-96.02,PP-2,Debit\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            gr_path = Path(tmp) / "gumroad.csv"
            gr_path.write_text(gumroad_csv, encoding="utf-8")
            gr_rep = inspect_csv(gr_path)
            self.assertEqual(gr_rep.platform, "gumroad")
            self.assertEqual(gr_rep.gross_sales, Decimal("70.00"))
            self.assertEqual(gr_rep.hidden_fees, Decimal("17.00"))
            self.assertEqual(gr_rep.refunds, Decimal("20.00"))
            self.assertEqual(gr_rep.reported_net, Decimal("33.00"))

            pp_path = Path(tmp) / "paypal.csv"
            pp_path.write_text(paypal_csv, encoding="utf-8")
            pp_rep = inspect_csv(pp_path)
            self.assertEqual(pp_rep.platform, "paypal")
            self.assertEqual(pp_rep.gross_sales, Decimal("100.00"))
            self.assertEqual(pp_rep.hidden_fees, Decimal("3.98"))
            self.assertEqual(pp_rep.reported_net, Decimal("96.02"))
            self.assertEqual(pp_rep.skipped_bank_transfers, 1)

    def test_cli_json_exit_zero(self) -> None:
        sample = (
            Path(__file__).resolve().parent.parent
            / "examples"
            / "sample_stripe.csv"
        )
        exit_code = main([str(sample), "--json", "--tax-rate", "25"])
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
