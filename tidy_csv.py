"""Clean messy sales CSVs, preserve an audit trail, and report sales summaries."""

import argparse
import csv
import os
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


FIELDS = ("date", "order_id", "region", "salesperson", "product",
          "category", "quantity", "unit_price")
OUTPUT_FIELDS = (*FIELDS, "total_price", "dq_flag")
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")
NUMBER_WORDS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve".split(),
    range(13),
))
PRODUCTS = {
    "laptop stand": ("Laptop Stand", "Accessories"),
    "wireless mouse": ("Wireless Mouse", "Accessories"),
    "usb-c dock": ("USB-C Dock", "Hardware"),
    "webcam": ("Webcam", "Hardware"),
    "headset": ("Headset", "Accessories"),
}
INCOMPLETE_FLAGS = ("missing_quantity", "missing_date", "missing_order_id",
                    "missing_salesperson")


def header_key(text):
    return re.sub(r"[\s_-]+", "", text.strip()).casefold()


def parse_date(text):
    for form in DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, form).date()
            return parsed.isoformat(), parsed
        except ValueError:
            pass
    return "", None


def parse_quantity(text):
    text = text.strip()
    if not text:
        return "", None, False
    try:
        value = Decimal(NUMBER_WORDS.get(text.casefold(), text))
        if value.is_finite() and value == value.to_integral_value():
            return str(int(value)), int(value), text.casefold() in NUMBER_WORDS
    except InvalidOperation:
        pass
    return text, None, False


def parse_price(text):
    raw = text.strip()
    if not raw:
        return "", None, False
    value = unicodedata.normalize("NFKC", raw).replace("\ufffd", "")
    value = value.replace("Â", "").replace("Ã", "")
    value = re.sub(r"[^\d,.\-]", "", value).replace(",", "")
    try:
        amount = Decimal(value)
        if amount.is_finite():
            changed = bool(re.search(r"[^\d,.\-\s]", raw))
            return f"{amount:.2f}", amount, changed
    except InvalidOperation:
        pass
    return raw, None, False


def clean_row(source, columns):
    row = {field: (source.get(columns[field]) or "").strip() for field in FIELDS}
    flags = []
    if any((source.get(columns[f]) or "") != row[f] for f in FIELDS):
        flags.append("trimmed_whitespace")

    raw = row["date"]
    row["date"], sort_date = parse_date(raw) if raw else ("", None)
    if not raw:
        flags.append("missing_date")
    elif not row["date"]:
        row["date"] = raw
        flags.append("invalid_date")
    elif row["date"] != raw:
        flags.append("standardized_date")

    if not row["order_id"]:
        flags.append("missing_order_id")

    for field in ("region", "salesperson"):
        raw = row[field]
        row[field] = raw.title()
        if raw and row[field] != raw:
            flags.append("standardized_casing")
    if not row["salesperson"]:
        row["salesperson"] = "Unassigned"
        flags.append("missing_salesperson")

    product_key = row["product"].casefold()
    canonical, inferred_category = PRODUCTS.get(
        product_key, (row["product"].title(), "")
    )
    if canonical != row["product"]:
        flags.append("standardized_casing")
    row["product"] = canonical

    raw = row["category"]
    if not raw and inferred_category:
        row["category"] = inferred_category
        flags.append("inferred_category")
    else:
        if raw:
            row["category"] = raw.title()
            if row["category"] != raw:
                flags.append("standardized_casing")
        else:
            row["category"] = ""
            flags.append("missing_category")

    raw = row["quantity"]
    row["quantity"], units, converted = parse_quantity(raw)
    if not row["quantity"]:
        flags.append("missing_quantity")
    elif units is None:
        flags.append("invalid_quantity")
    elif converted:
        flags.append("converted_text_qty")

    raw = row["unit_price"]
    row["unit_price"], price, price_changed = parse_price(raw)
    if raw and price is None:
        flags.append("invalid_unit_price")
    elif raw and price_changed:
        flags.append("standardized_unit_price")

    row["total_price"] = (
        f"{units * price:.2f}" if units is not None and price is not None else ""
    )
    row["dq_flag"] = "; ".join(dict.fromkeys(flags))
    return row, sort_date, units


def print_table(title, headers, rows):
    rows = [[str(value) for value in row] for row in rows]
    widths = [max(len(str(h)), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    print(f"\n{title}")
    print("  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(value.ljust(widths[i]) for i, value in enumerate(row)))


def grouped(rows, field):
    """Aggregate orders, units, and revenue by one row field."""
    groups = defaultdict(lambda: [0, 0, Decimal(0), 0])
    for row in rows:
        key = row[field] or "Unspecified"
        group = groups[key]
        group[0] += 1
        if row["_units"] is not None:
            group[1] += row["_units"]
        if row["_total"] is not None:
            group[2] += row["_total"]
            group[3] += 1
    return sorted(groups.items(), key=lambda item: (-item[1][2], item[0].casefold()))


def report(raw_count, rows, duplicates, flag_counts, clean_name, duplicate_name):
    priced = [r for r in rows if r["_total"] is not None]
    revenue = sum((r["_total"] for r in priced), Decimal(0))
    units = sum(r["_units"] or 0 for r in rows)
    dates = sorted({r["_date"] for r in rows if r["_date"]})
    aov = revenue / len(priced) if priced else Decimal(0)
    avg_units = units / len(priced) if priced else 0
    money = lambda value: f"£{value:,.2f}"
    label = lambda row: row["order_id"] or "[NO_ID]"
    largest, smallest = (max(priced, key=lambda r: r["_total"]),
                         min(priced, key=lambda r: r["_total"])) if priced else (None, None)
    kpis = [
        ("Date range", f"{dates[0]} to {dates[-1]}" if dates else "N/A"),
        ("Active trading days", len(dates)), ("Total priced orders", len(priced)),
        ("Total units sold", units), ("Total revenue", money(revenue)),
        ("Average order value", money(aov)), ("Average units per order", f"{avg_units:.2f}"),
        ("Largest order", f"{label(largest)} {money(largest['_total'])}" if largest else "N/A"),
        ("Smallest order", f"{label(smallest)} {money(smallest['_total'])}" if smallest else "N/A"),
    ]
    print_table("EXECUTIVE KPIs", ("Metric", "Value"), kpis)

    for field in ("category", "product", "region", "salesperson"):
        sales_group = field in ("category", "product")
        title = field.replace("_", " ").title()
        headers = (title, "Order Count", "Units Sold", "Revenue", "Revenue Share") if sales_group \
            else (title, "Orders", "Units", "Revenue", "AOV")
        table = [
            (name, count, qty, money(sales),
             f"{sales / revenue:.1%}" if sales_group and revenue else
             "0.0%" if sales_group else money(sales / priced_count if priced_count else 0))
            for name, (count, qty, sales, priced_count) in grouped(rows, field)
        ]
        print_table(title.upper(), headers, table)

    daily = defaultdict(Decimal)
    for row in rows:
        if row["_date"]:
            daily[row["_date"]] += row["_total"] or Decimal(0)
    peak = max(daily.items(), key=lambda item: item[1], default=None)
    low = min(daily.items(), key=lambda item: item[1], default=None)
    average = sum(daily.values(), Decimal(0)) / len(daily) if daily else Decimal(0)
    daily_rows = [
        ("Peak revenue day", f"{peak[0]} {money(peak[1])}" if peak else "N/A"),
        ("Lowest revenue day", f"{low[0]} {money(low[1])}" if low else "N/A"),
        ("Average daily revenue", money(average)),
    ]
    print_table("DAILY ACTIVITY", ("Metric", "Value"), daily_rows)

    incomplete = [
        (label(r), ", ".join(flag for flag in INCOMPLETE_FLAGS if flag in r["dq_flag"]))
        for r in rows if any(flag in r["dq_flag"] for flag in INCOMPLETE_FLAGS)
    ]
    audit_flags = (
        "trimmed_whitespace", "standardized_casing", "standardized_date",
        "standardized_unit_price", "converted_text_qty", "inferred_category",
        "kept_first_of_duplicate", "invalid_date", "invalid_quantity",
        "invalid_unit_price", "missing_category", *INCOMPLETE_FLAGS,
    )
    audit = [
        ("Raw rows", raw_count), ("Clean rows", len(rows)),
        ("Quarantined duplicate rows", len(duplicates)),
        ("Rows excluded from revenue (missing quantity)", sum(not r["quantity"] for r in rows)),
        *((flag, flag_counts[flag]) for flag in audit_flags if flag_counts[flag]),
        ("Quarantined file", duplicate_name), ("Clean output", clean_name),
    ]
    print_table("DATA QUALITY & QUARANTINE", ("Check", "Count / Details"), audit)
    print_table("INCOMPLETE ROWS", ("Order ID", "Data-quality flags"),
                incomplete or [("None", "")])


def save_outputs(directory, stem, timestamp, clean_rows, duplicates):
    number = 1
    while True:
        suffix = "" if number == 1 else f"_{number}"
        clean_path = directory / f"{stem}_cleaned_{timestamp}{suffix}.csv"
        duplicate_path = directory / f"{stem}_quarantine_{timestamp}{suffix}.csv"
        clean_file = duplicate_file = None
        try:
            clean_file = clean_path.open("x", encoding="utf-8", newline="")
            duplicate_file = duplicate_path.open("x", encoding="utf-8", newline="")
        except FileExistsError:
            if clean_file:
                clean_file.close()
                clean_path.unlink()
            if duplicate_file:
                duplicate_file.close()
                duplicate_path.unlink()
            number += 1
            continue
        except OSError:
            if clean_file:
                clean_file.close()
                clean_path.unlink()
            if duplicate_file:
                duplicate_file.close()
                duplicate_path.unlink()
            raise

        try:
            with clean_file, duplicate_file:
                writer = csv.DictWriter(clean_file, fieldnames=OUTPUT_FIELDS, lineterminator="\n")
                writer.writeheader()
                writer.writerows({f: row[f] for f in OUTPUT_FIELDS} for row in clean_rows)
                writer = csv.DictWriter(
                    duplicate_file, fieldnames=(*OUTPUT_FIELDS, "duplicate_reason"),
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerows(
                    {**row, "duplicate_reason": "exact duplicate; first instance kept"}
                    for row in duplicates
                )
            return clean_path, duplicate_path
        except (OSError, csv.Error):
            clean_path.unlink(missing_ok=True)
            duplicate_path.unlink(missing_ok=True)
            raise


def main():
    parser = argparse.ArgumentParser(description="Tidy sales CSV and print an audit summary.")
    parser.add_argument("input", nargs="?", type=Path, help="Input CSV; prompted for if omitted")
    parser.add_argument(
        "--output-dir", type=Path,
        default=Path(os.environ["OneDrive"]) / "myfiles" / "cleanedData"
        if os.environ.get("OneDrive") else None,
        help="Output folder (defaults to OneDrive/myfiles/cleanedData)",
    )
    args = parser.parse_args()
    source_path = args.input
    if source_path is None:
        entered = input("Enter the full path to messy_sales.csv: ").strip().strip("\"'")
        if not entered:
            parser.error("No input file path was provided.")
        source_path = Path(entered)

    output_dir = args.output_dir
    if output_dir is None:
        parser.error("OneDrive sync folder not found; supply --output-dir with a synced folder path.")
    try:
        output_dir = output_dir.expanduser()
        output_dir.mkdir(parents=True, exist_ok=True)
        output_dir = output_dir.resolve(strict=True)
        if not output_dir.is_dir():
            parser.error(f"Output destination is not a folder: {output_dir}")
    except OSError as error:
        parser.error(f"Cannot access output destination {output_dir}: {error}")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    try:
        with source_path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if not reader.fieldnames:
                raise ValueError("CSV has no header row.")
            columns = {header_key(h): h for h in reader.fieldnames}
            if len(columns) != len(reader.fieldnames):
                raise ValueError("Duplicate column names after case/separator normalization.")
            mapped = {f: columns.get(header_key(f)) for f in FIELDS}
            missing = [f for f, column in mapped.items() if column is None]
            if missing:
                raise ValueError("Missing columns: " + ", ".join(missing))
            source_rows = list(reader)
        if any(None in row for row in source_rows):
            raise ValueError("A row has more values than the header.")

        # Count raw row signatures first so the first copy can be flagged live.
        signatures = [
            tuple(row.get(h, "") or "" for h in reader.fieldnames)
            for row in source_rows
        ]
        signature_counts = Counter(signatures)
        seen, clean, quarantined = set(), [], []
        flags = Counter()
        print("ROW AUDIT")
        for number, (source, signature) in enumerate(zip(source_rows, signatures), 1):
            row, sort_date, units = clean_row(source, mapped)
            if signature_counts[signature] > 1 and signature not in seen:
                row["dq_flag"] = "; ".join(filter(None, (row["dq_flag"], "kept_first_of_duplicate")))
            if signature in seen:
                row["dq_flag"] = "; ".join(filter(None, (row["dq_flag"], "exact_duplicate_of_prior_row")))
                quarantined.append(row)
            else:
                seen.add(signature)
                clean.append((row, sort_date, units))
                flags.update(filter(None, row["dq_flag"].split("; ")))
            if row["dq_flag"]:
                print(f"Row {number:>3} | {row['order_id'] or '[NO_ID]':<10} | {row['dq_flag']}")

        clean.sort(key=lambda item: (
            item[1] is None or not item[0]["order_id"],
            item[1] or date.max,
            item[0]["order_id"],
        ))
        for row, sort_date, units in clean:
            row["_date"], row["_units"] = sort_date, units
            row["_total"] = Decimal(row["total_price"]) if row["total_price"] else None

        if source_path.resolve() in (
            (output_dir / f"{source_path.stem}_cleaned_{timestamp}.csv").resolve(),
            (output_dir / f"{source_path.stem}_quarantine_{timestamp}.csv").resolve(),
        ):
            raise ValueError("Input path must differ from output paths.")
        output_path, duplicate_path = save_outputs(
            output_dir, source_path.stem, timestamp,
            [row for row, *_ in clean], quarantined,
        )
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        parser.error(str(error))

    print(f"\nSaved {output_path} and {duplicate_path}")
    report(
        len(source_rows), [row for row, *_ in clean], quarantined, flags,
        output_path.name, duplicate_path.name,
    )


if __name__ == "__main__":
    main()
