#!/usr/bin/env python3
import argparse
import csv
import json
import os
import sys
from datetime import date, datetime, time
from typing import Any, Dict, Iterable, List, Optional

import requests
from dotenv import load_dotenv

DEFAULT_START_DATE = "2025-12-10"
DEFAULT_END_DATE = "2026-01-26"
DEFAULT_OUTPUT_PATH = "base_data/marchex_cdr.csv"
DEFAULT_PAGE_SIZE = 1000
API_URL_TEMPLATE = (
    "https://edgeapi.marchex.io/marketingedge/v5/api/groups/{group_id}/calls"
)


def parse_date(value: str) -> date:
    for fmt in ("%Y-%m-%d", "%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(
        f"Unsupported date format: {value}. Use YYYY-MM-DD or MM/DD/YY."
    )


def to_start_iso(day: date) -> str:
    return datetime.combine(day, time(0, 0)).strftime("%Y-%m-%dT%H:%M")


def to_end_iso(day: date) -> str:
    return datetime.combine(day, time(23, 59)).strftime("%Y-%m-%dT%H:%M")


def normalize_value(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=True)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def flatten_json(data: Any, parent_key: str = "") -> Dict[str, Any]:
    flattened: Dict[str, Any] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            next_key = f"{parent_key}.{key}" if parent_key else str(key)
            flattened.update(flatten_json(value, next_key))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            next_key = f"{parent_key}[{index}]" if parent_key else f"[{index}]"
            flattened.update(flatten_json(value, next_key))
    else:
        if parent_key:
            flattened[parent_key] = normalize_value(data)
    return flattened


def extract_records(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("calls", "callDetails", "data", "results", "items", "records"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return []


def record_group_id(record: Dict[str, Any]) -> Optional[str]:
    for key in ("group_id", "groupId"):
        if key in record:
            return str(record[key])
    group = record.get("group")
    if isinstance(group, dict):
        for key in ("id", "group_id", "groupId"):
            if key in group:
                return str(group[key])
    return None


def fetch_group_calls(
    session: requests.Session,
    headers: Dict[str, str],
    group_id: str,
    start_iso: str,
    end_iso: str,
    page_size: int,
) -> List[Dict[str, Any]]:
    page_number = 1
    collected: List[Dict[str, Any]] = []

    while True:
        params = {
            "StartDateUTC": start_iso,
            "EndDateUTC": end_iso,
            "pageNumber": page_number,
            "pageSize": page_size,
        }
        url = API_URL_TEMPLATE.format(group_id=group_id)
        response = session.get(url, headers=headers, params=params, timeout=60)
        if response.status_code >= 400:
            raise RuntimeError(
                f"Marchex API error {response.status_code}: {response.text}"
            )

        payload = response.json()
        records = extract_records(payload)
        if records:
            collected.extend(records)

        total_pages = None
        if isinstance(payload, dict):
            total_pages = payload.get("totalPages") or payload.get("pageCount")
            total_records = payload.get("totalRecords")
            if total_pages is None and total_records and page_size:
                total_pages = (int(total_records) + page_size - 1) // page_size

        if total_pages:
            if page_number >= int(total_pages):
                break
        else:
            if len(records) < page_size:
                break

        page_number += 1

    return collected


def parse_groups(value: str) -> List[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def build_fieldnames(rows: Iterable[Dict[str, Any]]) -> List[str]:
    fieldnames: List[str] = []
    for row in rows:
        for key in row.keys():
            if key not in fieldnames:
                fieldnames.append(key)
    return fieldnames


def write_csv(output_path: str, rows: List[Dict[str, Any]]) -> None:
    output_dir = os.path.dirname(output_path) or "."
    os.makedirs(output_dir, exist_ok=True)
    if not rows:
        open(output_path, "w", encoding="utf-8").close()
        print(f"No records found. Created empty file at {output_path}.")
        return
    fieldnames = build_fieldnames(rows)
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export Marchex call detail records to CSV."
    )
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", default=DEFAULT_END_DATE)
    parser.add_argument("--output", default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    args = parser.parse_args()

    load_dotenv()

    api_key = os.getenv("MARCHEX_API_KEY")
    subscription_key = os.getenv("MARCHEX_SUBSCRIPTION_KEY")
    groups_value = os.getenv("MARCHEX_GROUPS")

    if not api_key or not subscription_key or not groups_value:
        print(
            "Missing MARCHEX_API_KEY, MARCHEX_SUBSCRIPTION_KEY, or MARCHEX_GROUPS in .env",
            file=sys.stderr,
        )
        return 1

    groups = parse_groups(groups_value)
    if not groups:
        print("No valid group IDs found in MARCHEX_GROUPS.", file=sys.stderr)
        return 1

    start_iso = to_start_iso(parse_date(args.start_date))
    end_iso = to_end_iso(parse_date(args.end_date))

    headers = {
        "x-organization-token": api_key,
        "subscription-key": subscription_key,
    }

    session = requests.Session()
    all_rows: List[Dict[str, Any]] = []

    for group_id in groups:
        records = fetch_group_calls(
            session=session,
            headers=headers,
            group_id=group_id,
            start_iso=start_iso,
            end_iso=end_iso,
            page_size=args.page_size,
        )

        group_rows: List[Dict[str, Any]] = []
        for record in records:
            flattened = flatten_json(record)
            if "group_id" not in flattened and "groupId" not in flattened:
                flattened["group_id"] = group_id
            all_rows.append(flattened)
            group_rows.append(flattened)

        group_output = f"base_data/marchex_group_{group_id}.csv"
        write_csv(group_output, group_rows)

    output_path = args.output
    write_csv(output_path, all_rows)
    print(f"Wrote {len(all_rows)} records to {output_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
