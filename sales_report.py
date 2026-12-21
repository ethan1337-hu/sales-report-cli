"""Validate sales CSV and produce deterministic, JSON-serializable totals."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
import re

FIELDS = ("order_id", "date", "category", "quantity", "unit_price")
MAX_ROWS = 100_000
MAX_QUANTITY = 1_000_000
MAX_PRICE = Decimal("100000000.00")


class DataError(ValueError):
    """Invalid source data."""


def summarize(path: Path) -> dict:
    seen: set[str] = set()
    categories = defaultdict(lambda: {"orders": 0, "units": 0, "revenue": Decimal("0.00")})
    months = defaultdict(lambda: Decimal("0.00"))
    totals = {"orders": 0, "units": 0, "revenue": Decimal("0.00")}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != list(FIELDS):
            raise DataError("Expected header: " + ",".join(FIELDS))
        for index, row in enumerate(reader, 2):
            line = reader.line_num
            if index > MAX_ROWS + 1:
                raise DataError(f"Limit: {MAX_ROWS} rows")
            if None in row or any(v is None or not v.strip() for v in row.values()):
                raise DataError(f"Line {line}: missing or extra field")
            order_id, raw_date, category, raw_quantity, raw_price = (row[k].strip() for k in FIELDS)
            if len(order_id) > 100 or len(category) > 100:
                raise DataError(f"Line {line}: identifier/category too long")
            if order_id in seen:
                raise DataError(f"Line {line}: duplicate order_id")
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_date):
                    raise ValueError
                day = date.fromisoformat(raw_date)
                if not re.fullmatch(r"[0-9]{1,7}", raw_quantity):
                    raise ValueError
                qty = int(raw_quantity)
                if not 1 <= qty <= MAX_QUANTITY:
                    raise ValueError
                if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?", raw_price):
                    raise ValueError
                price = Decimal(raw_price)
                if price > MAX_PRICE:
                    raise ValueError
            except ValueError as exc:
                raise DataError(f"Line {line}: invalid date, quantity or unit_price") from exc
            seen.add(order_id)
            revenue = qty * price
            for target in (totals, categories[category]):
                target["orders"] += 1
                target["units"] += qty
                target["revenue"] += revenue
            months[day.isoformat()[:7]] += revenue

    def money(value: Decimal) -> str:
        return format(value, ".2f")

    def serializable(row: dict) -> dict:
        return {"orders": row["orders"], "units": row["units"], "revenue": money(row["revenue"])}

    return {
        "totals": serializable(totals),
        "categories": {key: serializable(categories[key]) for key in sorted(categories)},
        "monthly_revenue": {key: money(months[key]) for key in sorted(months)},
    }


def write_monthly_csv(path: Path, monthly: dict[str, str]) -> None:
    """Write numeric-only monthly values for Russian-locale Excel; never overwrite."""
    if path.suffix.lower() != ".csv":
        raise DataError("Monthly export needs a new .csv file")
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(("Год", "Месяц", "Выручка"))
        for key, amount in sorted(monthly.items()):
            year, month = key.split("-")
            writer.writerow((int(year), int(month), amount.replace(".", ",")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a sales report from a UTF-8 CSV")
    parser.add_argument("source", type=Path)
    parser.add_argument("--monthly-csv", type=Path, metavar="NEW.csv",
                        help="also save monthly revenue for Russian-locale Excel; must not exist")
    args = parser.parse_args(argv)
    try:
        # Validate all rows before creating the optional export.
        report = summarize(args.source)
        if args.monthly_csv is not None:
            write_monthly_csv(args.monthly_csv, report["monthly_revenue"])
    except (OSError, UnicodeError, csv.Error, DataError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
