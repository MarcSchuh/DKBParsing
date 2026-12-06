"""
Text normalization helpers used for matching transactions.
"""

import unicodedata


def normalize_text(value: object) -> str:
    """Normalize text for robust, case-insensitive matching.

    DKB exports sometimes contain decomposed umlauts (NFD, e.g. ``a`` followed by a
    combining diaeresis) and irregular runs of whitespace. Search strings and
    manual assignments are usually typed in composed form (NFC). This helper
    applies NFC normalization, lower-cases the text and collapses all whitespace
    to single spaces so both sides compare equal.

    Args:
        value: Text to normalize. Non-string values (e.g. ``None`` or NaN from
            pandas) are converted with ``str()``; ``None`` becomes ``""``.

    Returns:
        Normalized text.
    """
    if value is None:
        return ""
    text = unicodedata.normalize("NFC", str(value))
    return " ".join(text.lower().split())
