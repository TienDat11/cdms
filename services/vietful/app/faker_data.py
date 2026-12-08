import random
from typing import Any

from faker import Faker

CATEGORIES = [
    {"id": 1, "name": "Do gia dung"},
    {"id": 2, "name": "Thuc pham"},
    {"id": 3, "name": "My pham"},
    {"id": 4, "name": "Thoi trang"},
    {"id": 5, "name": "Dien tu"},
]

SKU_PREFIXES = ["PHO", "GIA", "THU", "MYP", "THO", "DIE", "VNM", "HCM", "HAN"]
SIZES = ["S", "M", "L", "XL", "Free", "250ml", "500g", "1kg"]
UNIT_SETS = [["CAI", "THUNG"], ["CAI"], ["HOP", "THUNG"], ["CHAI", "THUNG"]]


def generate_products(count: int, seed: int | None = None) -> list[dict[str, Any]]:
    fake = Faker()
    rng = random.Random(seed)
    if seed is not None:
        fake.seed_instance(seed)

    rows: list[dict[str, Any]] = []
    for idx in range(1, count + 1):
        prefix = rng.choice(SKU_PREFIXES)
        sku = f"{prefix}{idx:06d}"
        partner_sku = f"PTN-{sku}"
        company_word = fake.company().split(",")[0].strip()
        item_word = fake.word().title()
        product_name = f"{company_word} {item_word}"

        asset_roll = rng.random()
        if asset_roll < 0.85:
            asset_type = "Single"
        elif asset_roll < 0.95:
            asset_type = "Bundle"
        else:
            asset_type = "MultipleBarcodes"

        rows.append(
            {
                "sku": sku,
                "partner_sku": partner_sku,
                "product_name": product_name,
                "asset_type": asset_type,
                "has_serial": rng.random() < 0.1,
                "has_expiration": rng.random() < 0.1,
                "color": fake.color_name(),
                "size": rng.choice(SIZES),
                "description": fake.sentence(nb_words=10),
                "is_active": rng.random() < 0.95,
                "units": rng.choice(UNIT_SETS),
                "categories": [rng.choice(CATEGORIES)],
            }
        )
    return rows
