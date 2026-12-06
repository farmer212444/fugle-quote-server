"""Offline original-byte replay and fail-closed statement identity checks."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from alphamax.core import ContractError
from alphamax.financial_statement_receipts import parse_statement, replay

SOURCE = Path("alphamax/research/financial-statement-pilot")
NOTICES = Path("alphamax/research/financial-notice-pilot")


class FinancialStatementReceiptsTests(unittest.TestCase):
    def test_current_statement_reconciles_without_historical_admission(self):
        report = replay(SOURCE, NOTICES)
        self.assertEqual((report["before_shares_announced"],
                          report["after_shares_announced"],
                          report["current_statement_shares"]), (25637, 500000, 500000))
        self.assertEqual(report["admitted_historical_PIT_batches"], 0)
        self.assertFalse(report["first_filing_upload_time_verified"])
        self.assertFalse(report["formal_a_plus"])

    def test_wrong_period_or_duplicate_row_blocks(self):
        row = "<tr><td>母公司暨子公司所持有之母公司庫藏股股數（單位：股）</td>" \
              "<td>500,000</td><td></td><td>0</td><td></td><td>0</td><td></td></tr>"
        head = "<h2>合併資產負債表</h2><h4>本資料由汎瑋材料公司提供</h4>" \
               "<p>民國114年第2季 114年06月30日</p>"
        self.assertEqual(parse_statement((head + "<table>" + row + "</table>").encode()), 500000)
        with self.assertRaisesRegex(ContractError, "ISSUER_OR_PERIOD"):
            parse_statement((head.replace("第2季", "第3季") + "<table>" + row + "</table>").encode())
        with self.assertRaisesRegex(ContractError, "TARGET_ROW_NOT_UNIQUE"):
            parse_statement((head + "<table>" + row + row + "</table>").encode())

    def test_tampered_original_blocks_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(SOURCE, root / "statement")
            receipt = json.loads((root / "statement/receipt.json").read_text())
            (root / "statement" / receipt["original_path"]).write_bytes(b"tampered")
            with self.assertRaisesRegex(ContractError, "ARCHIVE_HASH"):
                replay(root / "statement", NOTICES)


if __name__ == "__main__":
    unittest.main()
