"""
Data models for DKB parsing.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class TransactionType(Enum):
    """Transaction type enumeration."""

    INCOME = "Eingang"
    EXPENSE = "Ausgang"


@dataclass
class Transaction:
    """Represents a single bank transaction."""

    booking_date: datetime
    value_date: datetime
    status: str
    payer: str
    recipient: str
    purpose: str
    transaction_type: TransactionType
    iban: str
    amount: float
    creditor_id: str | None = None
    mandate_reference: str | None = None
    customer_reference: str | None = None

    @classmethod
    def from_csv_row(cls, row: dict[str, Any]) -> "Transaction":
        """Create Transaction from CSV row data."""
        # Parse dates
        booking_date = datetime.strptime(row["Buchungsdatum"], "%d.%m.%y")
        value_date = datetime.strptime(row["Wertstellung"], "%d.%m.%y")

        # Parse amount (handle German number format)
        amount_str = (
            str(row["Betrag (€)"])
            .replace(".", "")
            .replace(",", ".")
            .replace("€", "")
            .strip()
        )
        amount = float(amount_str)

        # Determine transaction type
        transaction_type = (
            TransactionType.INCOME if amount >= 0 else TransactionType.EXPENSE
        )

        return cls(
            booking_date=booking_date,
            value_date=value_date,
            status=row["Status"],
            payer=row["Zahlungspflichtige*r"],
            recipient=row["Zahlungsempfänger*in"],
            purpose=row["Verwendungszweck"],
            transaction_type=transaction_type,
            iban=row["IBAN"],
            amount=amount,
            creditor_id=row.get("Gläubiger-ID"),
            mandate_reference=row.get("Mandatsreferenz"),
            customer_reference=row.get("Kundenreferenz"),
        )


@dataclass
class Category:
    """Represents a transaction category."""

    name: str
    display_name: str
    search_strings: list[str]
    regex_patterns: list[str] | None = None
    iban_patterns: list[str] | None = None
    expected_max_amount: float | None = None
    # Transfer categories (e.g. between own accounts) are recognized, but excluded
    # from category totals and income/expense sums.
    is_transfer: bool = False

    def __post_init__(self):
        if self.regex_patterns is None:
            object.__setattr__(self, "regex_patterns", [])
        if self.iban_patterns is None:
            object.__setattr__(self, "iban_patterns", [])


@dataclass
class ParsedTransaction:
    """A transaction with its assigned category."""

    transaction: Transaction
    category: Category | None
    search_matches: list[str] | None = None

    def __post_init__(self):
        if self.search_matches is None:
            object.__setattr__(self, "search_matches", [])


@dataclass
class BalanceCheck:
    """Account balance reconstruction for the parsed period.

    The DKB export header contains the account balance at the export date. From
    it, the balances at the start and end of the period are reconstructed using
    the booking dates of all transactions in the export.
    """

    statement_date: datetime
    statement_balance: float
    period_start: datetime
    period_end: datetime
    opening_balance: float
    closing_balance: float
    earliest_booking_date: datetime | None = None
    expected_closing_balance: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def difference(self) -> float | None:
        """Closing balance minus expected closing balance (if expected is set)."""
        if self.expected_closing_balance is None:
            return None
        return round(self.closing_balance - self.expected_closing_balance, 2)


@dataclass
class ParsingResult:
    """Result of parsing transactions."""

    parsed_transactions: list[ParsedTransaction]
    uncategorized_transactions: list[Transaction]
    category_totals: dict[str, float]
    total_income: float
    total_expenses: float
    transfer_transactions: list[Transaction] = field(default_factory=list)
    balance_check: BalanceCheck | None = None
