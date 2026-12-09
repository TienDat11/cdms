import io

from openpyxl import load_workbook

# Expected header row. Column order does not matter, missing optional
# columns are tolerated; sku or partnerSKU must be present per row.
EXPECTED_COLUMNS = [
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

# header text (lowercased) -> canonical column name, so hand-made files with
# "PARTNERSKU" or "isactive" still parse
_COLUMN_ALIASES = {col.lower(): col for col in EXPECTED_COLUMNS}


class ExcelError(Exception):
    pass


def parse_products(content: bytes, max_rows: int) -> tuple[list[dict], list[str]]:
    """Parse an uploaded xlsx into raw product dicts.

    Returns (rows, errors). Rows keep the original header keys so the
    ingestion layer can normalize them. Blank rows are skipped silently;
    rows without any sku-ish value come back as errors.
    """
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ExcelError(f"not a valid xlsx file: {exc}") from exc

    sheet = workbook.active
    rows_iter = sheet.iter_rows(values_only=True)
    try:
        header = next(rows_iter)
    except StopIteration:
        raise ExcelError("empty workbook")

    header = [_COLUMN_ALIASES.get(str(h).strip().lower(), str(h).strip()) if h is not None else ""
              for h in header]
    if "sku" not in header and "partnerSKU" not in header:
        raise ExcelError(f"header must contain at least one of {EXPECTED_COLUMNS[:2]}, got {header}")

    rows = []
    errors = []
    for line_no, values in enumerate(rows_iter, start=2):
        if all(v is None or str(v).strip() == "" for v in values):
            continue
        if len(rows) >= max_rows:
            raise ExcelError(f"file exceeds the maximum of {max_rows} data rows")
        row = {}
        for col, value in zip(header, values):
            if not col:
                continue
            if isinstance(value, str):
                value = value.strip()
            row[col] = value
        if not row.get("sku") and not row.get("partnerSKU"):
            errors.append(f"row {line_no}: missing sku and partnerSKU")
            continue
        # openpyxl reads booleans as bool, numbers as int/float; isActive
        # may arrive as the string "TRUE"/"1" from hand-made files. A blank
        # cell keeps the default (active) instead of being read as false.
        value = row.get("isActive")
        if value is not None and str(value).strip() != "":
            row["isActive"] = _parse_bool(value)
        rows.append(row)

    workbook.close()
    return rows, errors


def _parse_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "y")
    return bool(value)