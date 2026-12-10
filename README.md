# Tidy Sales CSV

`tidy_csv.py` cleans a messy sales CSV, saves a cleaned file and a duplicate
quarantine file, and prints a data-quality audit plus sales summaries.

## What it does

- Accepts the required columns `date`, `order_id`, `region`, `salesperson`,
  `product`, `category`, `quantity`, and `unit_price`. Header capitalization,
  spaces, hyphens, and underscores are ignored when matching column names.
- Trims whitespace; standardizes supported dates, casing, product names, and
  prices; converts written quantities from zero through twelve; and infers
  categories for known products.
- Adds a `total_price` and `dq_flag` to each cleaned row. Rows with data issues
  are retained and flagged so they can be reviewed.
- Keeps the first exact copy of each input row and writes later exact copies
  to a separate quarantine CSV.
- Sorts cleaned records by date and order ID, then prints KPI, product,
  category, region, salesperson, daily activity, and data-quality summaries.

Supported input date formats are `YYYY-MM-DD`, `DD/MM/YYYY`, and `DD-MM-YYYY`.
The input CSV must be UTF-8 (a UTF-8 BOM is also accepted).

## Run it

Python 3.8 or newer is recommended. The script uses only the Python standard
library; no package installation is needed.

From the folder containing `tidy_csv.py`, run:

```powershell
python .\tidy_csv.py "C:\path\to\messy_sales.csv"
```

By default, output files are saved under
`%OneDrive%\myfiles\cleanedData`. If OneDrive is not configured, specify an
output folder:

```powershell
python .\tidy_csv.py "C:\path\to\messy_sales.csv" --output-dir "C:\path\to\output"
```

You can also omit the input path to be prompted for it:

```powershell
python .\tidy_csv.py
```

Each run creates timestamped `<input>_cleaned_*.csv` and
`<input>_quarantine_*.csv` files in the output folder. The cleaned CSV includes
`total_price` and `dq_flag`; the quarantine CSV also includes
`duplicate_reason`. Existing output files are not overwritten.
