import contextlib
import csv
import json
import io
from pathlib import Path
import tempfile
import unittest

from sales_report import DataError, main, summarize

HEADER = "order_id,date,category,quantity,unit_price\n"


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "sales.csv"

    def write(self, text, encoding="utf-8"):
        self.path.write_text(text, encoding=encoding)
        return self.path

    def test_exact_decimal_summary(self):
        path = self.write(HEADER + "A,2026-01-15,Books,3,0.10\nB,2026-02-01,Books,2,1.25\nC,2026-02-02,Office,1,4.00\n")
        report = summarize(path)
        self.assertEqual(report["totals"], {"orders": 3, "units": 6, "revenue": "6.80"})
        self.assertEqual(report["monthly_revenue"], {"2026-01": "0.30", "2026-02": "6.50"})
        self.assertEqual(report["categories"]["Books"]["revenue"], "2.80")

    def test_utf8_bom_and_unicode(self):
        report = summarize(self.write(HEADER + "A,2026-01-01,Книги,1,99.99\n", "utf-8-sig"))
        self.assertIn("Книги", report["categories"])

    def test_empty_data(self):
        self.assertEqual(summarize(self.write(HEADER))["totals"]["revenue"], "0.00")

    def test_invalid_header(self):
        with self.assertRaises(DataError):
            summarize(self.write("id,date\n1,2026-01-01\n"))

    def test_duplicate_order(self):
        with self.assertRaisesRegex(DataError, "duplicate"):
            summarize(self.write(HEADER + "A,2026-01-01,X,1,2\nA,2026-01-02,Y,1,3\n"))

    def test_invalid_values(self):
        for day, quantity, price in [
            ("2026-02-30", "1", "3"), ("2026-01-01", "0", "3"),
            ("2026-01-01", "1", "-3"), ("2026-01-01", "1", "NaN"),
            ("2026-01-01", "1", "1.001"), ("20260101", "1", "2"),
        ]:
            with self.subTest(day=day, quantity=quantity, price=price), self.assertRaises(DataError):
                summarize(self.write(HEADER + f"A,{day},X,{quantity},{price}\n"))

    def test_missing_and_extra_fields(self):
        for row in ["A,2026-01-01,X,1\n", "A,2026-01-01,X,1,2,extra\n"]:
            with self.subTest(row=row), self.assertRaises(DataError):
                summarize(self.write(HEADER + row))

    def test_source_unchanged(self):
        p = self.write(HEADER + "A,2026-01-01,X,1,2\n")
        before = p.read_bytes()
        summarize(p)
        self.assertEqual(p.read_bytes(), before)

    def export(self, target):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(self.path), "--monthly-csv", str(target)])
        return code, out.getvalue(), err.getvalue()

    def test_monthly_export_excel_and_json(self):
        self.write(HEADER + "B,2026-02-02,Office,2,1.25\nA,2026-01-15,Books,3,0.10\nC,2026-02-12,Books,1,1.00\n")
        target = self.path.with_name("monthly.csv")
        code, stdout, stderr = self.export(target)
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), summarize(self.path))
        self.assertTrue(target.read_bytes().startswith(b"\xef\xbb\xbf"))
        with target.open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f, delimiter=";")), [
                ["Год", "Месяц", "Выручка"], ["2026", "1", "0,30"], ["2026", "2", "3,50"]])

    def test_export_never_overwrites_input_or_other_file(self):
        self.write(HEADER)
        target = self.path.with_name("existing.csv")
        target.write_bytes(b"untouched")
        for existing in [self.path, target]:
            before = existing.read_bytes()
            code, stdout, stderr = self.export(existing)
            self.assertEqual((code, stdout), (2, ""))
            self.assertTrue(stderr)
            self.assertEqual(existing.read_bytes(), before)

    def test_no_export_for_invalid_data(self):
        self.write(HEADER + "A,2026-01-01,X,1,2.50\nB,invalid,X,1,1\n")
        target = self.path.with_name("monthly.csv")
        self.assertEqual(self.export(target)[0], 2)
        self.assertFalse(target.exists())

    def test_negative_price_is_not_silently_exported(self):
        self.write(HEADER + "A,2026-02-01,X,1,-1.25\n")
        target = self.path.with_name("monthly.csv")
        self.assertEqual(self.export(target)[0], 2)
        self.assertFalse(target.exists())

    def test_empty_export_header_only_and_reject_wrong_extension(self):
        self.write(HEADER)
        wrong = self.path.with_name("report.xlsx")
        self.assertEqual(self.export(wrong)[0], 2)
        self.assertFalse(wrong.exists())
        target = self.path.with_name("empty.csv")
        self.assertEqual(self.export(target)[0], 0)
        self.assertEqual(target.read_text(encoding="utf-8-sig").splitlines(), ["Год;Месяц;Выручка"])

    def test_cli_invalid_input_has_no_report(self):
        p = self.write(HEADER + "A,2026-01-01,X,0,1\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(p)])
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("Error", err.getvalue())


if __name__ == "__main__":
    unittest.main()
