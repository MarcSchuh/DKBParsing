# DKB Parsing

A Python tool for parsing and categorizing DKB (Deutsche Kreditbank) account statement CSV exports.
Automatically categorizes transactions using search strings and regex patterns, supports manual assignments, and generates Excel-compatible output for easy integration into your budget spreadsheets.
It also offers AI-powered categorization suggestions using OpenRouter API to help categorize unknown transactions based on existing patterns.

## Standalone Executable (Recommended)

Download the pre-built executable from the [latest release](https://github.com/MarcSchuh/DKBParsing/releases/latest) - no installation required!

```bash
# Make executable
chmod +x dkbparsing

# Run
./dkbparsing /path/to/accounting.csv --config /path/to/cli_config.json \
  --start-date 01.07.25 --end-date 31.07.25
```

**Note:** Currently available for Linux only.

## Installation via apt (Linux)

The project is also available as an apt repository hosted on GitHub Pages
(amd64 only). See `docs/APT_REPO_SETUP.md` for the one-time repository setup.

```bash
sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://marcschuh.github.io/DKBParsing/public.key \
  | sudo gpg --dearmor -o /etc/apt/keyrings/dkbparsing.gpg
echo "deb [signed-by=/etc/apt/keyrings/dkbparsing.gpg] https://marcschuh.github.io/DKBParsing/ stable main" \
  | sudo tee /etc/apt/sources.list.d/dkbparsing.list
sudo apt update
sudo apt install dkbparsing
```

## Getting Ready

Install and sync dependencies:
```bash
uv sync
```

## Usage

### Configuration

Create a CLI configuration file (JSON) that specifies:
- `category_config`: Path to your categories JSON file
- `manual_assignments_file`: Path to your manual assignments JSON file
- `output_template`: (Optional) Path to household budget template file
- `output_format`: Output format - `"excel"`, `"summary"`, `"household"`, or `"both"`
- `openrouter_api_key`: (Optional) OpenRouter API key for AI-powered categorization suggestions
- `system_prompt_file`: (Optional) Path to system prompt file for AI categorization
- `user_prompt_file`: (Optional) Path to user prompt template file for AI categorization

**Note:** For AI-powered categorization, all three OpenRouter fields (`openrouter_api_key`, `system_prompt_file`, `user_prompt_file`) must be provided. If only some are provided, a warning will be shown and OpenRouter will not be called.

Example `cli_config.json`:
```json
{
  "category_config": "my_categories.json",
  "manual_assignments_file": "manual_assignments.json",
  "output_template": "household_template.txt",
  "output_format": "household",
  "openrouter_api_key": "sk-or-v1-...",
  "system_prompt_file": "examples/system_prompt.txt",
  "user_prompt_file": "examples/user_prompt.txt"
}
```

### Category Configuration

Categories are defined in a JSON file with search strings and optional regex patterns:

```json
{
  "lebensmittel": {
    "display_name": "Lebensmittel",
    "search_strings": ["REWE", "EDEKA"],
    "regex_patterns": [],
    "expected_max_amount": 300.0
  }
}
```

### Transfer categories

Transfers between your own accounts (e.g. from a broker account or between your
checking and joint account) are neither income nor expenses. Mark such a category
with `"is_transfer": true`:

```json
{
  "umbuchung": {
    "display_name": "Umbuchung",
    "search_strings": ["Scalable Capital", "Umschichtung"],
    "regex_patterns": [],
    "is_transfer": true
  }
}
```

Transfer transactions are no longer listed as uncategorized. They are excluded from
the category totals, from total income/expenses and from the household output, and
are listed separately as "Transfers (excluded from totals)".

### Text normalization

Search strings and manual assignments are matched case-insensitively after Unicode
NFC normalization and whitespace collapsing. DKB exports sometimes contain decomposed
umlauts (e.g. `a` + combining diaeresis instead of `ä`) or padded recipient names;
these now match search strings and manual assignments typed normally.

### Balance check

When `--start-date` and `--end-date` are given, the summary output contains a
balance check. It uses the balance from the export header ("Kontostand vom ...")
to reconstruct the opening and closing balance of the period (by booking date).
It warns if:

- the export does not cover the start of the period (e.g. the export starts on the
  5th, so transactions from the 1st to the 4th are missing),
- the export balance date lies before the end of the period,
- transactions have value date and booking date in different periods,
- the closing balance differs from `--expected-balance`, e.g. the target balance
  from your household spreadsheet:

```bash
dkbparsing export.csv --config config.json --start-date 01.11.26 --end-date 30.11.26 \
  --expected-balance 6.645,89
```

### Manual assignemnts
For transactions that you would like to assign only once to a categoryuse manual_assigments.
An example can be found at `examples/manual_assigments.json`:

```json
{
  "manual_assignments": [
    {
      "date": "01.08.22",
      "recipient": "PayPal Europe S.a.r.l. et Cie S.C.A",
      "purpose": "123",
      "category": "Hardware"
    },
    {
      "date": "31.07.22",
      "recipient": "AMAZON PAYMENTS EUROPE S.C.A.",
      "purpose": "303-",
      "category": "Hardware"
    }
  ]
}
```
The defined category must exist in your category file.

### AI-Powered Categorization (OpenRouter)

The tool can use AI to suggest categories for uncategorized transactions. This feature uses OpenRouter API with auto-routing to select the best AI model for the task.

#### Setup

1. **Get an OpenRouter API key:**
   - Sign up at [OpenRouter](https://openrouter.ai/)
   - Create an API key in your dashboard

2. **Create prompt files:**
   - **System Prompt** (`system_prompt.txt`): Defines the AI's role and behavior
   - **User Prompt Template** (`user_prompt.txt`): Template for the user message with placeholders

3. **Configure in `cli_config.json`:**
   ```json
   {
     "openrouter_api_key": "sk-or-v1-your-api-key",
     "system_prompt_file": "examples/system_prompt.txt",
     "user_prompt_file": "examples/user_prompt.txt"
   }
   ```

#### How It Works

When all three OpenRouter configuration fields are provided:
1. After parsing and categorization, uncategorized transactions are sent to OpenRouter
2. The AI analyzes the transactions along with existing manual assignments as context
3. The AI suggests appropriate categories based on patterns it identifies
4. Suggestions are displayed at the end of the output

#### Prompt Templates

The user prompt template supports placeholders:
- `{manual_assignments}`: Replaced with JSON of existing manual assignments
- `{uncategorized_transactions}`: Replaced with JSON of uncategorized transactions

Example `user_prompt.txt`:
```
## Existing Manual Assignments:
{manual_assignments}
## Uncategorized Transactions:
{uncategorized_transactions}
Please suggest categories for the uncategorized transactions based on the existing manual assignments as context. Return your suggestions in a clear format.
```

#### Example System Prompt

Example `system_prompt.txt`:
```
You are a financial transaction categorization assistant. Your task is to suggest appropriate categories for uncategorized bank transactions based on:
1. The transaction details (date, recipient, purpose, amount, IBAN, etc.)
2. Existing manual assignments that serve as examples of categorization patterns
Analyze the uncategorized transactions and suggest categories that match the patterns seen in the manual assignments.
```


### Basic Usage

**Parse a CSV file:**
```bash
python -m dkbparsing.cli /path/to/accounting.csv --config /path/to/cli_config.json
```

**Filter by date range:**
```bash
python -m dkbparsing.cli /path/to/accounting.csv --config /path/to/cli_config.json \
  --start-date 01.07.25 --end-date 31.07.25
```

**Add a new category:**
```bash
python -m dkbparsing.cli /path/to/accounting.csv --config /path/to/cli_config.json \
  --add-category "faz" "FAZ" "Frankfurter Allgemeine"
```

**Add a manual assignment:**
```bash
python -m dkbparsing.cli /path/to/accounting.csv --config /path/to/cli_config.json \
  --add-manual 01.01.99 "Parkhaus GmbH 123" "VISA Debitkartenumsatz" "car-expenses"
```

### Output Formats

**Excel Format** (`output_format: "excel"`):
Generates category totals and uncategorized transactions in a format ready to copy-paste into Excel.

**Summary Format** (`output_format: "summary"`):
Provides a detailed summary including:
- Total transactions processed
- Categorized vs uncategorized counts
- Total income and expenses
- Net balance
- Category totals
- Warnings for categories exceeding expected maximum amounts

**Household Format** (`output_format: "household"`):
Generates output based on a template file. The template should contain category display names (one per line), and the output will match the template order with amounts. Empty lines in the template are preserved.

Example template (`household_template.txt`):
```
Einkommen


Miete
Strom
Kleidung
Essen
```

This generates output like:
```
5312,5
12,30



1500,00
37,90
173,15
```

You can copy this directly into your Excel spreadsheet!

### Examples

See the `examples/` directory for:
- Sample category configuration (`categories.json`)
- Example CLI configuration (`cli_config.json`)
- Household budget template (`household_template.txt`)
- Manual assignments example (`manual_assignments.json`)
- System prompt for AI categorization (`system_prompt.txt`)
- User prompt template for AI categorization (`user_prompt.txt`)

## License

See LICENSE file for details.
