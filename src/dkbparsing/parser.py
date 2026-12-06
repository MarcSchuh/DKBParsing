"""
Main parser class that orchestrates the parsing process.
"""

from datetime import datetime, timedelta
from pathlib import Path

from .category_manager import CategoryManager
from .csv_parser import DKBCSVParser
from .models import BalanceCheck, ParsedTransaction, ParsingResult, Transaction
from .output_formatter import ExcelFormatter, HouseholdFormatter, SummaryFormatter


class DKBParser:
    """Main parser class for DKB transactions."""

    def __init__(
        self,
        category_file: Path,
        manual_assignments_file: Path,
    ):
        self.csv_parser = DKBCSVParser()
        self.category_manager = CategoryManager(category_file, manual_assignments_file)
        self.excel_formatter = ExcelFormatter()
        self.summary_formatter = SummaryFormatter()

    def parse_file(
        self,
        file_path: str,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        expected_closing_balance: float | None = None,
    ) -> ParsingResult:
        """
        Parse a DKB CSV file and categorize transactions.

        Args:
            file_path: Path to the CSV file
            start_date: Optional start date filter
            end_date: Optional end date filter
            expected_closing_balance: Optional balance expected at end_date (e.g.
                the "soll" balance from the household book). Requires start_date
                and end_date.

        Returns:
            ParsingResult object
        """
        # Parse CSV file
        transactions = self.csv_parser.parse_file(file_path)
        all_transactions = list(transactions)

        balance_check = None
        if start_date and end_date:
            statement = self.csv_parser.read_statement_balance(file_path)
            if statement:
                balance_check = self._build_balance_check(
                    all_transactions,
                    statement[0],
                    statement[1],
                    start_date,
                    end_date,
                    expected_closing_balance,
                )

        # Apply date filter if provided
        if start_date and end_date:
            transactions = self.csv_parser.filter_by_date_range(
                transactions,
                start_date,
                end_date,
            )

        # Categorize transactions
        parsed_transactions = self.category_manager.categorize_transactions(
            transactions,
        )

        # Calculate totals
        category_totals = self._calculate_category_totals(parsed_transactions)
        total_income, total_expenses = self._calculate_income_expenses(
            parsed_transactions,
        )

        # Separate categorized, transfers and uncategorized
        uncategorized = [
            pt.transaction for pt in parsed_transactions if not pt.category
        ]
        transfers = [
            pt.transaction
            for pt in parsed_transactions
            if pt.category and pt.category.is_transfer
        ]

        return ParsingResult(
            parsed_transactions=parsed_transactions,
            uncategorized_transactions=uncategorized,
            category_totals=category_totals,
            total_income=total_income,
            total_expenses=total_expenses,
            transfer_transactions=transfers,
            balance_check=balance_check,
        )

    @staticmethod
    def _build_balance_check(
        transactions: list[Transaction],
        statement_date: datetime,
        statement_balance: float,
        start_date: datetime,
        end_date: datetime,
        expected_closing_balance: float | None = None,
    ) -> BalanceCheck:
        """Reconstruct opening/closing balance of the period from the export.

        Balances are based on booking dates (Buchungsdatum), because the bank
        balance changes on the booking date. The period filter for categorization
        uses value dates; small shifts at the period boundary are therefore
        possible and reported as a hint.
        """
        warnings: list[str] = []
        period_end_exclusive = end_date + timedelta(days=1)

        booked_after_end = sum(
            t.amount for t in transactions if t.booking_date >= period_end_exclusive
        )
        booked_in_period = sum(
            t.amount
            for t in transactions
            if start_date <= t.booking_date < period_end_exclusive
        )
        closing_balance = round(statement_balance - booked_after_end, 2)
        opening_balance = round(closing_balance - booked_in_period, 2)

        earliest = min((t.booking_date for t in transactions), default=None)
        if earliest is None or earliest > start_date:
            first = earliest.strftime("%d.%m.%y") if earliest else "-"
            warnings.append(
                f"Export deckt den Zeitraum nicht vollständig ab: frühester Umsatz am "
                f"{first}, Zeitraum beginnt am {start_date.strftime('%d.%m.%y')}. "
                "Umsätze am Periodenanfang fehlen; Kategoriesummen sind unvollständig "
                "und der Anfangssaldo ist nicht belastbar.",
            )
        if statement_date < end_date:
            warnings.append(
                f"Kontostand im Export ist vom {statement_date.strftime('%d.%m.%Y')}, "
                f"also vor dem Periodenende {end_date.strftime('%d.%m.%y')}. "
                "Der Endsaldo bezieht sich daher auf den Exporttag.",
            )

        boundary_shift = [
            t
            for t in transactions
            if t.amount != 0
            and (start_date <= t.value_date <= end_date)
            != (start_date <= t.booking_date < period_end_exclusive)
        ]
        if boundary_shift:
            warnings.append(
                f"{len(boundary_shift)} Umsatz/Umsätze mit Wertstellung und Buchungsdatum "
                "in verschiedenen Perioden (Kategorisierung nutzt die Wertstellung, der "
                "Saldo das Buchungsdatum).",
            )

        check = BalanceCheck(
            statement_date=statement_date,
            statement_balance=statement_balance,
            period_start=start_date,
            period_end=end_date,
            opening_balance=opening_balance,
            closing_balance=closing_balance,
            earliest_booking_date=earliest,
            expected_closing_balance=expected_closing_balance,
            warnings=warnings,
        )
        difference = check.difference
        if difference is not None and abs(difference) >= 0.01:
            check.warnings.append(
                f"Endsaldo weicht vom erwarteten Kontostand ab: Ist {closing_balance:.2f} € "
                f"vs. Soll {expected_closing_balance:.2f} € (Differenz {difference:+.2f} €).",
            )
        return check

    def add_category(
        self,
        name: str,
        display_name: str,
        search_strings: list[str] | None = None,
        regex_patterns: list[str] | None = None,
    ) -> None:
        """Add a new category."""
        from .models import Category

        category = Category(
            name=name,
            display_name=display_name,
            search_strings=search_strings or [],
            regex_patterns=regex_patterns or [],
        )
        self.category_manager.add_category(category)

    def add_search_string(self, category_name: str, search_string: str) -> None:
        """Add a search string to a category."""
        self.category_manager.add_search_string(category_name, search_string)

    def remove_search_string(self, category_name: str, search_string: str) -> None:
        """Remove a search string from a category."""
        self.category_manager.remove_search_string(category_name, search_string)

    def add_manual_assignment(
        self,
        date: str,
        recipient: str,
        purpose: str,
        category_name: str,
        amount: float | None = None,
    ) -> None:
        """Add a manual assignment for a specific transaction. Amount is optional."""
        self.category_manager.add_manual_assignment(
            date,
            recipient,
            purpose,
            category_name,
            amount,
        )

    def remove_manual_assignment(self, date: str, recipient: str, purpose: str) -> None:
        """Remove a manual assignment."""
        self.category_manager.remove_manual_assignment(date, recipient, purpose)

    def format_for_excel(
        self,
        result: ParsingResult,
        category_order: list[str] | None = None,
    ) -> str:
        """Format result for Excel output."""
        if category_order:
            self.excel_formatter.category_order = category_order
        return self.excel_formatter.format_for_excel(result)

    def format_summary(self, result: ParsingResult) -> str:
        """Format summary information."""
        warnings = self._check_expected_max_amounts(result)
        return self.summary_formatter.format_summary(result, warnings)

    def _check_expected_max_amounts(self, result: ParsingResult) -> list[str]:
        """
        Check if any categories exceed their expected maximum amounts.

        Returns:
            List of warning messages for categories that exceed expected maximum
        """
        warnings = []

        for category_display_name, total_amount in result.category_totals.items():
            # Find the category by display_name
            category = None
            for cat in self.category_manager.categories.values():
                if cat.display_name == category_display_name:
                    category = cat
                    break

            if category and category.expected_max_amount is not None:
                # Use absolute value for comparison (for expenses, total_amount is negative)
                abs_total = abs(total_amount)
                if abs_total > category.expected_max_amount:
                    warnings.append(
                        f"Ungewöhnlicher Umsatz in '{category_display_name}': "
                        f"{abs_total:.2f} € (erwartet max. {category.expected_max_amount:.2f} €)",
                    )

        return warnings

    def format_household(self, result: ParsingResult, template_file: str) -> str:
        """Format output for household budget integration.

        Template file should contain category display names directly, one per line.
        Income can be specified with 'einkommen' in the template line name.
        """
        household_formatter = HouseholdFormatter(template_file)
        return household_formatter.format_household_output(result)

    def _calculate_category_totals(
        self,
        parsed_transactions: list[ParsedTransaction],
    ) -> dict:
        """Calculate totals for each category."""
        totals = {}

        for parsed_transaction in parsed_transactions:
            if (
                parsed_transaction.category
                and not parsed_transaction.category.is_transfer
            ):
                category_name = parsed_transaction.category.display_name
                amount = parsed_transaction.transaction.amount

                if category_name not in totals:
                    totals[category_name] = 0.0
                totals[category_name] += amount

        return totals

    def _calculate_income_expenses(
        self,
        parsed_transactions: list[ParsedTransaction],
    ) -> tuple[float, float]:
        """Calculate total income and expenses."""
        total_income = 0.0
        total_expenses = 0.0

        for parsed_transaction in parsed_transactions:
            if parsed_transaction.category and parsed_transaction.category.is_transfer:
                continue
            amount = parsed_transaction.transaction.amount
            if amount >= 0:
                total_income += amount
            else:
                total_expenses += amount

        return total_income, total_expenses
