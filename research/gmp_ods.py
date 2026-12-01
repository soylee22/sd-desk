"""Minimal ODS reader. Uses only the standard library, so the project needs no odfpy.

Returns {sheet_name: list of rows}. Each row is a list of cell values (float, str or None).
"""
from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
}
T = "{%s}" % NS["table"]
O = "{%s}" % NS["office"]
MAX_REPEAT = 200  # trailing empty cells and rows repeat thousands of times


def _cell_value(cell: ET.Element):
    kind = cell.get(O + "value-type")
    if kind in ("float", "percentage", "currency"):
        return float(cell.get(O + "value"))
    if kind == "date":
        return cell.get(O + "date-value")
    text = "".join(p.text or "" for p in cell.iter("{%s}p" % NS["text"]))
    if not text:
        text = " ".join("".join(p.itertext()) for p in cell.findall("text:p", NS))
    return text.strip() or None


def read_ods(path: str | Path) -> dict[str, list[list]]:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("content.xml"))
    sheets: dict[str, list[list]] = {}
    for table in root.iter(T + "table"):
        rows: list[list] = []
        for row in table.iter(T + "table-row"):
            values: list = []
            for cell in row:
                if cell.tag not in (T + "table-cell", T + "covered-table-cell"):
                    continue
                n = min(int(cell.get(T + "number-columns-repeated", "1")), MAX_REPEAT)
                values.extend([_cell_value(cell)] * n)
            while values and values[-1] is None:
                values.pop()
            n_rows = min(int(row.get(T + "number-rows-repeated", "1")), MAX_REPEAT)
            rows.extend([values] * n_rows)
        while rows and not rows[-1]:
            rows.pop()
        sheets[table.get(T + "name")] = rows
    return sheets


if __name__ == "__main__":
    import sys

    for name, rows in read_ods(sys.argv[1]).items():
        print(f"===== {name}: {len(rows)} rows")
        for r in rows[: int(sys.argv[2]) if len(sys.argv) > 2 else 15]:
            print(r[:16])
