"""
Finalize step — run after all consumers have drained the queue.

Writes a 'status' column and an 'error' column back into the original Excel
file (or a CSV alongside it, which is far faster for 1 M+ rows).

Usage:
  python finalize.py            # writes customers_result.csv (fast, recommended)
  python finalize.py --excel    # patches the original .xlsx (slower, ~2-3 min for 1 M rows)
"""

import argparse
import csv
import os
import sys
import openpyxl
from config import Config
from status_tracker import init_db, count_by_status, get_all_statuses

cfg = Config()


# ── CSV mode (recommended for large files) ─────────────────────────────────────

def _write_csv(statuses: list[dict]) -> str:
    out_path = cfg.EXCEL_PATH.replace(".xlsx", "_result.csv")
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["row_index", "email", "name", "status", "attempts", "error"]
        )
        writer.writeheader()
        writer.writerows(statuses)
    return out_path


# ── Excel mode (patches original file in-place) ────────────────────────────────

def _write_excel(statuses: list[dict]) -> str:
    print("Loading workbook… (this may take a minute for large files)")
    wb = openpyxl.load_workbook(cfg.EXCEL_PATH)
    ws = wb.active

    # Locate or add STATUS / ERROR columns
    headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    status_col = _ensure_col(ws, headers, "status")
    error_col = _ensure_col(ws, headers, "send_error")

    status_map = {r["row_index"]: r for r in statuses}

    print(f"Writing statuses to {len(statuses):,} rows…")
    for data_row_num, row in enumerate(ws.iter_rows(min_row=2), start=1):
        rec = status_map.get(data_row_num)
        if rec is None:
            continue
        row[status_col - 1].value = rec["status"]
        row[error_col - 1].value = rec["error"] or ""

    out_path = cfg.EXCEL_PATH.replace(".xlsx", "_result.xlsx")
    print(f"Saving to {out_path}…")
    wb.save(out_path)
    wb.close()
    return out_path


def _ensure_col(ws, headers: list, col_name: str) -> int:
    """Return 1-based column index, adding the header if missing."""
    for i, h in enumerate(headers, start=1):
        if str(h or "").lower() == col_name.lower():
            return i
    new_col = len(headers) + 1
    ws.cell(row=1, column=new_col, value=col_name)
    headers.append(col_name)
    return new_col


# ── Entry point ────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--excel", action="store_true", help="Patch the original .xlsx (slow)")
    args = parser.parse_args()

    init_db()
    summary = count_by_status()
    print("\nStatus summary:")
    for status, count in sorted(summary.items()):
        print(f"  {status:<10} {count:>10,}")
    print()

    statuses = get_all_statuses()
    if not statuses:
        print("No records found in status DB. Run the producer first.")
        sys.exit(1)

    if args.excel:
        out = _write_excel(statuses)
    else:
        out = _write_csv(statuses)

    print(f"\nOutput written to: {os.path.abspath(out)}")


if __name__ == "__main__":
    main()
