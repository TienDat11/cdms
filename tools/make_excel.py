"""Generate a sample Excel product upload spreadsheet."""

import argparse
import random
from pathlib import Path

from faker import Faker
from openpyxl import Workbook

COLUMNS = [
    "sku",
    "partnerSKU",
    "productName",
    "assetType",
    "color",
    "size",
    "description",
    "isActive",
    "unitCode",
]
PREFIXES = ["PHO", "GIA", "THU", "MYP", "THO", "DIE"]
SIZES = ["S", "M", "L", "XL", "Free", "500g"]
UNITS = ["CAI", "HOP", "THUNG", "CHAI"]


def build_rows(count: int, seed: int | None, dup_rows: int) -> list[list]:
    fake = Faker()
    rng = random.Random(seed)
    if seed is not None:
        fake.seed_instance(seed)

    rows: list[list] = []
    for idx in range(1, count + 1):
        prefix = rng.choice(PREFIXES)
        sku = f"{prefix}{idx:06d}"
        partner_sku = f"PTN-{sku}"
        name = f"{fake.company().split(',')[0].strip()} {fake.word().title()}"
        asset_type = rng.choice(["Single", "Single", "Single", "Bundle"])
        rows.append(
            [
                sku,
                partner_sku,
                name,
                asset_type,
                fake.color_name(),
                rng.choice(SIZES),
                fake.sentence(nb_words=8),
                rng.random() < 0.95,
                rng.choice(UNITS),
            ]
        )

    if dup_rows > 0 and rows:
        for _ in range(dup_rows):
            rows.append(list(rng.choice(rows)))

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate sample product upload Excel file.")
    parser.add_argument("--rows", type=int, default=50, help="Number of base product rows")
    parser.add_argument("--seed", type=int, default=None, help="Optional random seed")
    parser.add_argument(
        "--dup-rows",
        type=int,
        default=0,
        help="Number of duplicate rows to append",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("tools/sample_upload.xlsx"),
        help="Output .xlsx path",
    )
    args = parser.parse_args()

    rows = build_rows(args.rows, args.seed, args.dup_rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "Products"
    ws.append(COLUMNS)
    for row in rows:
        ws.append(row)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.out)
    print(f"Wrote {len(rows)} rows ({args.dup_rows} duplicates) to {args.out}")


if __name__ == "__main__":
    main()
