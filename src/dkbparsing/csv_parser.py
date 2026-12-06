"""
CSV parsing functionality for DKB exports.
"""

import logging
import re
from datetime import datetime

import pandas as pd

from .models import Transaction

logger = logging.getLogger(__name__)

_BALANCE_PATTERN = re.compile(
    r'Kontostand vom (\d{2}\.\d{2}\.\d{4}):?"?\s*;\s*"?\s*(-?[\d.]+(?:,\d+)?)',
)


def parse_german_amount(value: str) -> float:
    """Parse a German formatted amount like ``-1.234,56 €`` into a float."""
    cleaned = value.replace("€", "").replace("\xa0", "").strip()
    cleaned = cleaned.replace(".", "").replace(",", ".")
    return float(cleaned)


class DKBCSVParser:
    """Parser for DKB CSV export files."""

    def __init__(
        self,
        encoding: str = "utf-8",
        delimiter: str = ";",
        skiprows: int = 4,
    ):
        self.encoding = encoding
        self.delimiter = delimiter
        self.skiprows = skiprows

    def parse_file(self, file_path: str) -> list[Transaction]:
        """
        Parse a DKB CSV file and return list of transactions.

        Args:
            file_path: Path to the CSV file

        Returns:
            List of Transaction objects
        """
        try:
            df = pd.read_csv(
                file_path,
                delimiter=self.delimiter,
                encoding=self.encoding,
                skiprows=self.skiprows,
                # Read everything as text: otherwise pandas infers numeric dtypes
                # (e.g. "2.500" would become 2.5 if a column has no comma values).
                dtype=str,
            )

            # Clean up column names
            df.columns = df.columns.str.strip()

            # Convert to list of dictionaries
            rows = df.to_dict("records")

            transactions = []
            for row in rows:
                try:
                    transaction = Transaction.from_csv_row(
                        {str(column): value for column, value in row.items()},
                    )
                    transactions.append(transaction)
                except (ValueError, KeyError, TypeError) as e:
                    logger.warning(f"Could not parse transaction row: {e}")
                    continue

            return transactions

        except Exception as e:
            raise ValueError(f"Error parsing CSV file: {e}") from e

    def read_statement_balance(
        self,
        file_path: str,
        max_header_lines: int = 10,
    ) -> tuple[datetime, float] | None:
        """
        Read the account balance from the header of a DKB export.

        DKB exports contain a line like ``"Kontostand vom 06.12.2026:";"7.408,51 €"``.

        Args:
            file_path: Path to the CSV file
            max_header_lines: Number of lines at the top of the file to inspect

        Returns:
            Tuple of (statement date, balance) or None if no balance line is found
        """
        try:
            with open(file_path, encoding="utf-8-sig") as f:
                for _ in range(max_header_lines):
                    line = f.readline()
                    if not line:
                        break
                    match = _BALANCE_PATTERN.search(line)
                    if match:
                        statement_date = datetime.strptime(match.group(1), "%d.%m.%Y")
                        return statement_date, parse_german_amount(match.group(2))
        except (OSError, UnicodeDecodeError, ValueError) as e:
            logger.warning(f"Could not read account balance from {file_path}: {e}")
        return None

    def filter_by_date_range(
        self,
        transactions: list[Transaction],
        start_date: datetime,
        end_date: datetime,
    ) -> list[Transaction]:
        """
        Filter transactions by date range.

        Args:
            transactions: List of transactions to filter
            start_date: Start date (inclusive)
            end_date: End date (inclusive)

        Returns:
            Filtered list of transactions
        """
        return [t for t in transactions if start_date <= t.value_date <= end_date]
