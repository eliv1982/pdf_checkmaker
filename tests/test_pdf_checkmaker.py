import csv
import json
import math
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pdf_checkmaker as pc


class ParseDecimalTests(unittest.TestCase):
    def test_integer_and_decimal(self):
        self.assertEqual(pc.parse_decimal(100, "price"), Decimal("100"))
        self.assertEqual(pc.parse_decimal("100.50", "price"), Decimal("100.50"))

    def test_comma_decimal(self):
        self.assertEqual(pc.parse_decimal("12,5", "qty"), Decimal("12.5"))

    def test_zero_values_allowed(self):
        self.assertEqual(pc.parse_decimal(0, "price"), Decimal("0"))
        self.assertEqual(pc.parse_decimal("0", "qty"), Decimal("0"))

    def test_rejects_negative(self):
        with self.assertRaises(ValueError):
            pc.validate_records(
                [{"invoice_id": "A", "product_name": "X", "price": -1, "qty": 1}]
            )

    def test_rejects_nan_and_infinity(self):
        with self.assertRaises(ValueError):
            pc.parse_decimal(float("nan"), "price")
        with self.assertRaises(ValueError):
            pc.parse_decimal(float("inf"), "price")

    def test_rejects_malformed_string(self):
        with self.assertRaises(ValueError):
            pc.parse_decimal("abc", "price")


class ValidationTests(unittest.TestCase):
    def test_groups_multiple_line_items(self):
        records = pc.validate_records(
            [
                {"invoice_id": "INV-1", "product_name": "A", "price": "10", "qty": "2"},
                {"invoice_id": "INV-1", "product_name": "B", "price": "5.5", "qty": "1"},
            ]
        )
        self.assertEqual(len(records), 2)
        self.assertEqual(pc.unique_invoice_ids(records), ["INV-1"])

    def test_requires_invoice_id_on_every_row(self):
        with self.assertRaisesRegex(ValueError, "invoice_id"):
            pc.validate_records([{"product_name": "A", "price": 1, "qty": 1}])

    def test_rejects_empty_invoice_id(self):
        with self.assertRaisesRegex(ValueError, "invoice_id"):
            pc.validate_records([{"invoice_id": "  ", "product_name": "A", "price": 1, "qty": 1}])

    def test_requires_product_name(self):
        with self.assertRaisesRegex(ValueError, "название"):
            pc.validate_records([{"invoice_id": "A", "price": 1, "qty": 1}])

    def test_accepts_product_field(self):
        records = pc.validate_records(
            [{"invoice_id": "A", "product": "Книга", "price": 10, "qty": 1}]
        )
        self.assertEqual(pc.get_product_name(records[0]), "Книга")

    def test_cyrillic_content(self):
        records = pc.validate_records(
            [{"invoice_id": "СЧ-001", "product_name": "Товар «Ёж»", "price": "100,5", "qty": 2}]
        )
        self.assertEqual(records[0][pc.INVOICE_ID_FIELD], "СЧ-001")

    def test_json_root_must_be_list(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"invoice_id": "A"}, f)
            path = Path(f.name)
        try:
            with self.assertRaisesRegex(ValueError, "список"):
                pc.read_data_file(path)
        finally:
            path.unlink()


class MoneyTests(unittest.TestCase):
    def test_decimal_total_without_float_drift(self):
        items = pc.validate_records(
            [
                {"invoice_id": "A", "product_name": "X", "price": "0.1", "qty": "3"},
                {"invoice_id": "A", "product_name": "Y", "price": "0.2", "qty": "1"},
            ]
        )
        total = pc.compute_total(items)
        self.assertEqual(total, Decimal("0.50"))

    def test_multi_line_aggregation(self):
        items = pc.validate_records(
            [
                {"invoice_id": "A", "product_name": "X", "price": "100.50", "qty": "2"},
                {"invoice_id": "A", "product_name": "Y", "price": "250", "qty": "1"},
            ]
        )
        self.assertEqual(pc.compute_total(items), Decimal("451.00"))

    def test_awkward_decimal_line_total_rounds_half_up(self):
        # 0.15 * 0.30 = 0.045 (exact in Decimal) -> HALF_UP -> 0.05, not the
        # 0.04 a binary-float multiply-then-round would produce.
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "0.15", "qty": "0.30"}]
        )
        display = pc.items_for_template(items)
        self.assertEqual(display[0]["line_total"], "0.05")
        self.assertEqual(pc.format_money(pc.compute_total(items)), "0.05")

    def test_sum_of_displayed_line_totals_equals_displayed_total(self):
        # Two lines of 0.01 * 0.50 each round to 0.01 individually; the
        # document total must be the SUM of those rounded line totals (0.02),
        # not a round-after-sum of the exact amounts (which would give 0.01).
        items = pc.validate_records(
            [
                {"invoice_id": "A", "product_name": "X", "price": "0.01", "qty": "0.50"},
                {"invoice_id": "A", "product_name": "Y", "price": "0.01", "qty": "0.50"},
            ]
        )
        display = pc.items_for_template(items)
        line_totals = [Decimal(row["line_total"]) for row in display]
        self.assertEqual(line_totals, [Decimal("0.01"), Decimal("0.01")])
        displayed_total = pc.format_money(pc.compute_total(items))
        self.assertEqual(displayed_total, "0.02")
        self.assertEqual(Decimal(displayed_total), sum(line_totals))

    def test_no_template_side_multiplication_needed(self):
        # items_for_template must expose an already-rounded line_total string;
        # templates only interpolate it, they never multiply price * qty.
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "3.33", "qty": "3"}]
        )
        display = pc.items_for_template(items)
        self.assertEqual(display[0]["line_total"], "9.99")
        self.assertIsInstance(display[0]["line_total"], str)


class QuantityPrecisionTests(unittest.TestCase):
    def test_integer_quantity(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "1", "qty": "1"}]
        )
        self.assertEqual(items[0]["qty"], Decimal("1"))
        self.assertEqual(pc.format_quantity(items[0]["qty"]), "1")

    def test_one_and_a_half(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "1", "qty": "1.5"}]
        )
        self.assertEqual(items[0]["qty"], Decimal("1.5"))
        self.assertEqual(pc.format_quantity(items[0]["qty"]), "1.5")

    def test_small_quantity_not_rounded_to_zero(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "1", "qty": "0.004"}]
        )
        self.assertEqual(items[0]["qty"], Decimal("0.004"))
        self.assertGreater(items[0]["qty"], 0)
        self.assertEqual(pc.format_quantity(items[0]["qty"]), "0.004")

    def test_multiple_decimal_quantity(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "1", "qty": "2.12345"}]
        )
        self.assertEqual(items[0]["qty"], Decimal("2.12345"))
        self.assertEqual(pc.format_quantity(items[0]["qty"]), "2.12345")

    def test_negative_quantity_rejected(self):
        with self.assertRaisesRegex(ValueError, "количество"):
            pc.validate_records(
                [{"invoice_id": "A", "product_name": "X", "price": "1", "qty": "-1"}]
            )

    def test_zero_quantity_allowed(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "X", "price": "1", "qty": "0"}]
        )
        self.assertEqual(items[0]["qty"], Decimal("0"))


class ProductNameNormalizationTests(unittest.TestCase):
    def test_blank_primary_alias_falls_back_to_secondary(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": " ", "name": "Visible", "price": "1", "qty": "1"}]
        )
        self.assertEqual(items[0]["product_name"], "Visible")
        display = pc.items_for_template(items)
        self.assertEqual(display[0]["product_name"], "Visible")

    def test_nan_primary_alias_falls_back_and_does_not_render_nan(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": float("nan"), "name": "Real Name", "price": "1", "qty": "1"}]
        )
        self.assertEqual(items[0]["product_name"], "Real Name")
        display = pc.items_for_template(items)
        self.assertNotIn("nan", display[0]["product_name"].lower())

    def test_none_primary_alias_falls_back(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": None, "product": "Fallback", "price": "1", "qty": "1"}]
        )
        self.assertEqual(items[0]["product_name"], "Fallback")

    def test_all_aliases_missing_rejected(self):
        with self.assertRaisesRegex(ValueError, "название"):
            pc.validate_records(
                [{"invoice_id": "A", "product_name": " ", "name": None, "product": float("nan"), "price": "1", "qty": "1"}]
            )


class JsonElementValidationOrderTests(unittest.TestCase):
    def test_first_entry_non_object_raises_clear_error(self):
        with self.assertRaisesRegex(ValueError, "Строка 1"):
            pc.validate_records(
                [42, {"invoice_id": "X", "product_name": "P", "price": "1", "qty": "1"}]
            )

    def test_later_entry_non_object_raises_clear_error(self):
        with self.assertRaisesRegex(ValueError, "Строка 2"):
            pc.validate_records(
                [{"invoice_id": "X", "product_name": "P", "price": "1", "qty": "1"}, 42]
            )

    def test_empty_list_rejected(self):
        with self.assertRaises(ValueError):
            pc.validate_records([])


class JsonDecimalPreservationTests(unittest.TestCase):
    LONG_QTY = Decimal("0.12345678901234567890123456789")

    def _write_json_fixture(self, tmp, body):
        path = Path(tmp) / "data.json"
        path.write_text(body, encoding="utf-8")
        return path

    def test_long_decimal_literal_survives_json_load(self):
        body = (
            '[{"invoice_id": "J1", "product_name": "X", "price": 1, '
            '"qty": 0.12345678901234567890123456789}]'
        )
        with tempfile.TemporaryDirectory() as tmp:
            records = pc.read_data_file(self._write_json_fixture(tmp, body))
            self.assertIsInstance(records[0]["qty"], Decimal)
            self.assertEqual(records[0]["qty"], self.LONG_QTY)

    def test_long_decimal_survives_validation(self):
        body = (
            '[{"invoice_id": "J1", "product_name": "X", "price": 1, '
            '"qty": 0.12345678901234567890123456789}]'
        )
        with tempfile.TemporaryDirectory() as tmp:
            records = pc.validate_records(pc.read_data_file(self._write_json_fixture(tmp, body)))
            self.assertEqual(records[0]["qty"], self.LONG_QTY)

    def test_small_decimal_0_004(self):
        body = '[{"invoice_id": "J2", "product_name": "X", "price": 1, "qty": 0.004}]'
        with tempfile.TemporaryDirectory() as tmp:
            records = pc.validate_records(pc.read_data_file(self._write_json_fixture(tmp, body)))
            self.assertEqual(records[0]["qty"], Decimal("0.004"))

    def test_ordinary_decimal_1_5(self):
        body = '[{"invoice_id": "J3", "product_name": "X", "price": 1.5, "qty": 2}]'
        with tempfile.TemporaryDirectory() as tmp:
            records = pc.read_data_file(self._write_json_fixture(tmp, body))
            self.assertIsInstance(records[0]["price"], Decimal)
            self.assertEqual(records[0]["price"], Decimal("1.5"))
            validated = pc.validate_records(records)
            self.assertEqual(validated[0]["price"], Decimal("1.50"))

    def test_integer_literal(self):
        body = '[{"invoice_id": "J4", "product_name": "X", "price": 2, "qty": 2}]'
        with tempfile.TemporaryDirectory() as tmp:
            records = pc.read_data_file(self._write_json_fixture(tmp, body))
            self.assertIsInstance(records[0]["price"], int)
            validated = pc.validate_records(records)
            self.assertEqual(validated[0]["price"], Decimal("2.00"))
            self.assertEqual(validated[0]["qty"], Decimal("2"))

    def test_decimal_string_still_supported(self):
        records = pc.validate_records(
            [{"invoice_id": "J5", "product_name": "X", "price": "1.5", "qty": "0.004"}]
        )
        self.assertEqual(records[0]["price"], Decimal("1.50"))
        self.assertEqual(records[0]["qty"], Decimal("0.004"))

    def test_monetary_invariant_after_json_high_precision_qty(self):
        body = (
            '[{"invoice_id": "J6", "product_name": "X", "price": 10, "qty": 0.004},'
            '{"invoice_id": "J6", "product_name": "Y", "price": 0.01, "qty": 0.50}]'
        )
        with tempfile.TemporaryDirectory() as tmp:
            items = pc.validate_records(pc.read_data_file(self._write_json_fixture(tmp, body)))
            display = pc.items_for_template(items)
            line_totals = [Decimal(row["line_total"]) for row in display]
            displayed_total = pc.format_money(pc.compute_total(items))
            self.assertEqual(Decimal(displayed_total), sum(line_totals))
            self.assertEqual(items[0]["qty"], Decimal("0.004"))


class CsvTextualNaPreservationTests(unittest.TestCase):
    def _write_csv(self, tmp, rows):
        path = Path(tmp) / "data.csv"
        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["invoice_id", "product_name", "price", "qty"])
            for row in rows:
                writer.writerow(row)
        return path

    def test_invoice_id_na_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["NA", "Товар", "10", "1"]])
            records = pc.read_data_file(path)
            items = pc.validate_records(records)
            self.assertEqual(items[0][pc.INVOICE_ID_FIELD], "NA")

    def test_invoice_id_n_a_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["N/A", "Товар", "10", "1"]])
            records = pc.read_data_file(path)
            items = pc.validate_records(records)
            self.assertEqual(items[0][pc.INVOICE_ID_FIELD], "N/A")

    def test_invoice_id_null_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["null", "Товар", "10", "1"]])
            records = pc.read_data_file(path)
            items = pc.validate_records(records)
            self.assertEqual(items[0][pc.INVOICE_ID_FIELD], "null")

    def test_product_name_na_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["INV-1", "NA", "10", "1"]])
            records = pc.read_data_file(path)
            items = pc.validate_records(records)
            self.assertEqual(items[0]["product_name"], "NA")

    def test_blank_invoice_id_still_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["", "Товар", "10", "1"]])
            records = pc.read_data_file(path)
            with self.assertRaisesRegex(ValueError, "invoice_id"):
                pc.validate_records(records)

    def test_blank_product_name_still_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["INV-1", "", "10", "1"]])
            records = pc.read_data_file(path)
            with self.assertRaisesRegex(ValueError, "название"):
                pc.validate_records(records)

    def test_leading_zero_id_still_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_csv(tmp, [["001", "Товар", "10", "1"]])
            records = pc.read_data_file(path)
            items = pc.validate_records(records)
            self.assertEqual(items[0][pc.INVOICE_ID_FIELD], "001")


class CsvIdentifierPreservationTests(unittest.TestCase):
    def test_leading_zero_invoice_id_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "ids.csv"
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["invoice_id", "product_name", "price", "qty"])
                writer.writerow(["001", "Товар", "10", "1"])
                writer.writerow(["000123", "Другой товар", "5", "2"])

            records = pc.read_data_file(csv_path)
            items = pc.validate_records(records)
            ids = pc.unique_invoice_ids(items)
            self.assertIn("001", ids)
            self.assertIn("000123", ids)

            pdf_path = pc.build_pdf_path(Path(tmp) / "output", "001", timestamp="20250101_120000")
            self.assertIn("001", pdf_path.name)


class FilenameTests(unittest.TestCase):
    def test_traversal_and_separators(self):
        safe = pc.sanitize_invoice_id_for_filename("../evil")
        self.assertNotIn("/", safe)
        self.assertNotIn("\\", safe)
        self.assertNotIn("..", safe)

    def test_windows_invalid_characters(self):
        safe = pc.sanitize_invoice_id_for_filename('CON:<>|?*')
        self.assertNotIn(":", safe)
        self.assertNotIn("<", safe)

    def test_unicode_id_preserved(self):
        safe = pc.sanitize_invoice_id_for_filename("СЧ-001")
        self.assertEqual(safe, "СЧ-001")

    def test_ordinary_id_unchanged(self):
        self.assertEqual(pc.sanitize_invoice_id_for_filename("INV-001"), "INV-001")

    def test_output_stays_inside_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output"
            pdf_path = pc.build_pdf_path(out, "../../secret", timestamp="20250101_120000")
            self.assertTrue(str(pdf_path).startswith(str(out.resolve())))


class OutputCollisionTests(unittest.TestCase):
    def test_existing_file_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output"
            out.mkdir()
            first = pc.build_pdf_path(out, "INV-1", timestamp="20250101_120000")
            first.write_bytes(b"%PDF-original")

            second = pc.build_pdf_path(out, "INV-1", timestamp="20250101_120000")
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_bytes(), b"%PDF-original")
            self.assertTrue(str(second).startswith(str(out.resolve())))

    def test_sanitized_collision_creates_distinct_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output"
            out.mkdir()
            # "A/B" and "A\\B" both sanitize to "A_B" — simulate the first
            # having already been generated, then request the second.
            first = pc.build_pdf_path(out, "A/B", timestamp="20250101_120000")
            first.write_bytes(b"%PDF-first")

            second = pc.build_pdf_path(out, "A\\B", timestamp="20250101_120000")
            self.assertNotEqual(first, second)
            self.assertTrue(str(second).startswith(str(out.resolve())))
            self.assertEqual(first.read_bytes(), b"%PDF-first")


class ViewerReportingTests(unittest.TestCase):
    def test_generation_success_reported_even_if_open_returns_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "doc.pdf"
            pdf_path.write_bytes(b"%PDF-1.4")
            with patch.object(pc.webbrowser, "open", return_value=False):
                opened = pc.open_pdf_in_system(pdf_path)
            self.assertFalse(opened)
            self.assertTrue(pdf_path.is_file())

    def test_open_returns_true_when_webbrowser_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "doc.pdf"
            pdf_path.write_bytes(b"%PDF-1.4")
            with patch.object(pc.webbrowser, "open", return_value=True):
                opened = pc.open_pdf_in_system(pdf_path)
            self.assertTrue(opened)

    def test_open_exception_does_not_affect_generated_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "doc.pdf"
            pdf_path.write_bytes(b"%PDF-1.4")
            with patch.object(pc.webbrowser, "open", side_effect=OSError("no viewer")):
                with self.assertRaises(OSError):
                    pc.open_pdf_in_system(pdf_path)
            # PDF generation itself is untouched by the viewer failure.
            self.assertTrue(pdf_path.is_file())
            self.assertEqual(pdf_path.read_bytes(), b"%PDF-1.4")


class RenderingTests(unittest.TestCase):
    def test_html_escapes_user_values(self):
        template = pc.TEMPLATES_DIR / "invoice_classic.html"
        context = {
            "invoice_id": "<script>alert(1)</script>",
            "items": [
                {
                    "product_name": "<b>unsafe</b>",
                    "price": "10.00",
                    "qty": "1",
                    "line_total": "10.00",
                }
            ],
            "total": "10.00",
            "date": "01.01.2025",
            "payment_terms": 'Terms & "notes"',
        }
        html = pc.render_html(template, context)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;b&gt;unsafe&lt;/b&gt;", html)
        self.assertIn("Terms &amp;", html)
        self.assertTrue('&#34;notes&#34;' in html or "&quot;notes&quot;" in html)

    def test_template_outside_templates_dir_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
            f.write("<html></html>")
            outside = Path(f.name)
        try:
            with self.assertRaises(ValueError):
                pc.resolve_template_path(outside)
        finally:
            outside.unlink()

    def _valid_context(self):
        items = pc.validate_records(
            [{"invoice_id": "A", "product_name": "Товар", "price": "10", "qty": "2"}]
        )
        return {
            "invoice_id": "A",
            "items": pc.items_for_template(items),
            "total": pc.format_money(pc.compute_total(items)),
            "date": "01.01.2025",
            "payment_terms": pc.PAYMENT_TERMS,
        }

    def test_all_shipped_templates_render_with_strict_undefined(self):
        context = self._valid_context()
        for template_path in pc.scan_templates():
            html = pc.render_html(template_path, context)
            self.assertIn("Товар", html)

    def test_strict_undefined_fails_clearly_on_typo(self):
        import jinja2

        bad_template = pc.TEMPLATES_DIR / "_tmp_strict_undefined_probe.html"
        bad_template.write_text("<html>{{ this_variable_does_not_exist }}</html>", encoding="utf-8")
        try:
            with self.assertRaises(jinja2.exceptions.UndefinedError):
                pc.render_html(bad_template, self._valid_context())
        finally:
            bad_template.unlink()


class PdfSmokeTest(unittest.TestCase):
    def test_weasyprint_generates_valid_pdf_signature(self):
        try:
            from weasyprint import HTML
        except ImportError:
            self.skipTest("WeasyPrint недоступен")

        template = pc.TEMPLATES_DIR / "invoice_modern.html"
        items = pc.validate_records(
            [{"invoice_id": "SMOKE-1", "product_name": "Тест", "price": "10", "qty": "1"}]
        )
        context = {
            "invoice_id": "SMOKE-1",
            "items": pc.items_for_template(items),
            "total": pc.format_money(pc.compute_total(items)),
            "date": "01.01.2025",
            "payment_terms": pc.PAYMENT_TERMS,
        }
        html = pc.render_html(template, context)

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = pc.build_pdf_path(tmp, "SMOKE-1", timestamp="20250101_120000")
            pc.html_to_pdf(html, pdf_path, extra_css=pc.CYRILLIC_CSS)
            data = pdf_path.read_bytes()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertGreater(pdf_path.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main()
