"""Tests for balance reconciliation, text normalization and transfer categories."""

import json
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path

import pytest

from dkbparsing.category_manager import CategoryManager
from dkbparsing.csv_parser import DKBCSVParser, parse_german_amount
from dkbparsing.models import Category, Transaction, TransactionType
from dkbparsing.output_formatter import ExcelFormatter, SummaryFormatter
from dkbparsing.parser import DKBParser
from dkbparsing.text_utils import normalize_text

HEADER = (
    '"Buchungsdatum";"Wertstellung";"Status";"Zahlungspflichtige*r";'
    '"Zahlungsempfänger*in";"Verwendungszweck";"Umsatztyp";"IBAN";"Betrag (€)";'
    '"Gläubiger-ID";"Mandatsreferenz";"Kundenreferenz"'
)


def _row(booking, value, recipient, purpose, amount, iban="DE00"):
    return (
        f'"{booking}";"{value}";"Gebucht";"Marc";"{recipient}";"{purpose}";'
        f'"Ausgang";"{iban}";"{amount}";"";"";""'
    )


def _write_csv(path: Path, rows: list[str], balance: str, balance_date: str) -> None:
    lines = [
        '\ufeff"Girokonto";"DE87120300001075370831"',
        "",
        f'"Kontostand vom {balance_date}:";"{balance} €"',
        '""',
        HEADER,
        *rows,
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _tx(recipient="Shop", purpose="Kauf", amount=-10.0, day=10):
    date = datetime(2026, 11, day)
    return Transaction(
        booking_date=date,
        value_date=date,
        status="Gebucht",
        payer="Marc",
        recipient=recipient,
        purpose=purpose,
        transaction_type=TransactionType.EXPENSE,
        iban="DE00",
        amount=amount,
    )


@pytest.fixture
def workdir():
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


def _write_categories(path: Path, extra: dict | None = None) -> None:
    data = {
        "lebensmittel": {
            "display_name": "Lebensmittel",
            "search_strings": ["Merzenich Bäckereien", "REWE"],
            "regex_patterns": [],
        },
        "umbuchung": {
            "display_name": "Umbuchung",
            "search_strings": ["Scalable Capital", "Umschichtung"],
            "regex_patterns": [],
            "is_transfer": True,
        },
    }
    if extra:
        data.update(extra)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class TestNormalizeText:
    def test_nfd_and_nfc_are_equal(self):
        nfd = unicodedata.normalize("NFD", "Bäckerei")
        assert nfd != "Bäckerei"
        assert normalize_text(nfd) == normalize_text("Bäckerei")

    def test_case_and_whitespace(self):
        assert (
            normalize_text("  PayPal   Europe\tS.a.r.l. ") == "paypal europe s.a.r.l."
        )

    def test_non_strings(self):
        assert normalize_text(None) == ""
        assert normalize_text(float("nan")) == "nan"


class TestNormalizedMatching:
    def test_search_string_matches_decomposed_umlaut(self, workdir):
        _write_categories(workdir / "cat.json")
        manager = CategoryManager(workdir / "cat.json", workdir / "manual.json")
        tx = _tx(recipient=unicodedata.normalize("NFD", "Merzenich Bäckereien"))
        category, _ = manager.categorize_transaction(tx)
        assert category is not None
        assert category.name == "lebensmittel"

    def test_manual_assignment_matches_normalized(self, workdir):
        _write_categories(workdir / "cat.json")
        manual = {
            "manual_assignments": [
                {
                    "date": "10.11.26",
                    "recipient": "PayPal Europe S.a.r.l. et Cie S.C.A",
                    "purpose": "Café Müller",
                    "category": "lebensmittel",
                },
            ],
        }
        (workdir / "manual.json").write_text(json.dumps(manual), encoding="utf-8")
        manager = CategoryManager(workdir / "cat.json", workdir / "manual.json")
        tx = _tx(
            recipient="PayPal Europe S.a.r.l. et Cie S.C.A      ",
            purpose=unicodedata.normalize("NFD", "CAFÉ  Müller"),
        )
        category, matches = manager.categorize_transaction(tx)
        assert category is not None
        assert category.name == "lebensmittel"
        assert matches == ["manual assignment"]

    def test_empty_search_string_does_not_match_everything(self, workdir):
        _write_categories(
            workdir / "cat.json",
            {"leer": {"display_name": "Leer", "search_strings": ["  "]}},
        )
        manager = CategoryManager(workdir / "cat.json", workdir / "manual.json")
        category, _ = manager.categorize_transaction(_tx(recipient="Irgendwer"))
        assert category is None


class TestTransferCategory:
    def test_is_transfer_persists(self, workdir):
        _write_categories(workdir / "cat.json")
        manager = CategoryManager(workdir / "cat.json", workdir / "manual.json")
        assert manager.categories["umbuchung"].is_transfer is True
        assert manager.categories["lebensmittel"].is_transfer is False
        manager.save_categories()
        saved = json.loads((workdir / "cat.json").read_text(encoding="utf-8"))
        assert saved["umbuchung"]["is_transfer"] is True
        assert "is_transfer" not in saved["lebensmittel"]

    def test_transfers_excluded_from_totals(self, workdir):
        _write_categories(workdir / "cat.json")
        _write_csv(
            workdir / "export.csv",
            [
                _row("12.11.26", "12.11.26", "Scalable Capital", "", "2.500"),
                _row("11.11.26", "11.11.26", "REWE", "Einkauf", "-20,5"),
                _row("10.11.26", "10.11.26", "Unbekannt", "???", "-5"),
            ],
            "1.000,00",
            "30.11.2026",
        )
        parser = DKBParser(workdir / "cat.json", workdir / "manual.json")
        result = parser.parse_file(str(workdir / "export.csv"))

        assert "Umbuchung" not in result.category_totals
        assert result.category_totals == {"Lebensmittel": -20.5}
        assert result.total_income == 0.0
        assert result.total_expenses == pytest.approx(-25.5)
        assert [t.recipient for t in result.transfer_transactions] == [
            "Scalable Capital",
        ]
        assert [t.recipient for t in result.uncategorized_transactions] == [
            "Unbekannt",
        ]

        excel = ExcelFormatter().format_for_excel(result)
        assert "Transfers (excluded from totals):" in excel
        # Uncategorized block stays last, so tools reading it are not affected
        assert excel.index("Transfers") < excel.index("Uncategorized")
        summary = SummaryFormatter.format_summary(result)
        assert "Transfers (excluded from totals): 1 transactions, net 2500.00 €" in (
            summary
        )


class TestStatementBalance:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("19.312,88 €", 19312.88), ("-1.234,5", -1234.5), ("7", 7.0)],
    )
    def test_parse_german_amount(self, raw, expected):
        assert parse_german_amount(raw) == pytest.approx(expected)

    def test_read_statement_balance(self, workdir):
        _write_csv(workdir / "e.csv", [], "19.312,88", "06.12.2026")
        result = DKBCSVParser().read_statement_balance(str(workdir / "e.csv"))
        assert result == (datetime(2026, 12, 6), pytest.approx(19312.88))

    def test_read_statement_balance_missing(self, workdir):
        (workdir / "e.csv").write_text('"Girokonto";"X"\n', encoding="utf-8")
        assert DKBCSVParser().read_statement_balance(str(workdir / "e.csv")) is None


class TestBalanceCheck:
    def _parse(self, workdir, rows, expected=None, start=(1, 11), end=(30, 11)):
        _write_categories(workdir / "cat.json")
        _write_csv(workdir / "export.csv", rows, "1.000,00", "06.12.2026")
        parser = DKBParser(workdir / "cat.json", workdir / "manual.json")
        return parser.parse_file(
            str(workdir / "export.csv"),
            datetime(2026, start[1], start[0]),
            datetime(2026, end[1], end[0]),
            expected_closing_balance=expected,
        )

    def test_closing_and_opening_balance(self, workdir):
        result = self._parse(
            workdir,
            [
                _row("02.12.26", "02.12.26", "REWE", "Dez", "-100"),
                _row("15.11.26", "15.11.26", "REWE", "Nov", "-50"),
                _row("01.11.26", "01.11.26", "Arbeitgeber", "Gehalt", "300"),
                _row("30.10.26", "30.10.26", "REWE", "Okt", "-10"),
            ],
        )
        check = result.balance_check
        assert check is not None
        assert check.closing_balance == pytest.approx(1100.0)
        assert check.opening_balance == pytest.approx(850.0)
        assert check.warnings == []
        assert check.difference is None

    def test_gap_at_period_start_is_reported(self, workdir):
        result = self._parse(
            workdir,
            [_row("05.11.26", "05.11.26", "REWE", "Nov", "-50")],
        )
        check = result.balance_check
        assert check is not None
        assert any("nicht vollständig" in w for w in check.warnings)

    def test_expected_balance_difference(self, workdir):
        result = self._parse(
            workdir,
            [
                _row("15.11.26", "15.11.26", "REWE", "Nov", "-50"),
                _row("30.10.26", "30.10.26", "REWE", "Okt", "-10"),
            ],
            expected=1075.96,
        )
        check = result.balance_check
        assert check is not None
        assert check.difference == pytest.approx(-75.96)
        assert any("Differenz -75.96" in w for w in check.warnings)
        summary = SummaryFormatter.format_summary(result)
        assert "Kontostand-Abgleich" in summary
        assert "Erwarteter Endsaldo: 1075.96 €" in summary

    def test_boundary_shift_hint(self, workdir):
        result = self._parse(
            workdir,
            [
                _row("01.12.26", "30.11.26", "Shop", "Abschluss", "-3"),
                _row("01.12.26", "30.11.26", "DKB", "Pflichtinfo", "0"),
                _row("30.10.26", "30.10.26", "REWE", "Okt", "-10"),
            ],
        )
        check = result.balance_check
        assert check is not None
        assert any(
            w.startswith("1 Umsatz") and "Wertstellung und Buchungsdatum" in w
            for w in check.warnings
        )

    def test_no_balance_check_without_period(self, workdir):
        _write_categories(workdir / "cat.json")
        _write_csv(workdir / "export.csv", [], "1,00", "06.12.2026")
        parser = DKBParser(workdir / "cat.json", workdir / "manual.json")
        assert parser.parse_file(str(workdir / "export.csv")).balance_check is None


class TestCLIExpectedBalance:
    def test_cli_reports_difference(self, workdir):
        _write_categories(workdir / "cat.json")
        _write_csv(
            workdir / "export.csv",
            [
                _row("15.11.26", "15.11.26", "REWE", "Nov", "-50"),
                _row("30.10.26", "30.10.26", "REWE", "Okt", "-10"),
            ],
            "1.000,00",
            "06.12.2026",
        )
        config = {
            "category_config": str(workdir / "cat.json"),
            "manual_assignments_file": str(workdir / "manual.json"),
            "output_format": "summary",
        }
        (workdir / "config.json").write_text(json.dumps(config), encoding="utf-8")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "dkbparsing.cli",
                str(workdir / "export.csv"),
                "--config",
                str(workdir / "config.json"),
                "--start-date",
                "01.11.26",
                "--end-date",
                "30.11.26",
                "--expected-balance",
                "1.075,96",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "Differenz -75.96 €" in proc.stderr


def test_category_default_is_not_transfer():
    assert Category(name="x", display_name="X", search_strings=[]).is_transfer is False
