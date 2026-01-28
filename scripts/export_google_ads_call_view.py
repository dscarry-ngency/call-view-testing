#!/usr/bin/env python3
import argparse
import csv
import json
import os
import sys
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

from dotenv import load_dotenv
from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException
from google.protobuf.json_format import MessageToDict

DEFAULT_START_DATE = "2025-12-10"
DEFAULT_END_DATE = "2026-01-26"
DEFAULT_OUTPUT_PATH = "base_data/google_ads_call_view.csv"
DEFAULT_PAGE_SIZE = 10000


def parse_date(value: str) -> date:
    for fmt in ("%Y-%m-%d", "%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(
        f"Unsupported date format: {value}. Use YYYY-MM-DD or MM/DD/YY."
    )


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


def normalize_customer_id(value: str) -> str:
    return value.replace("-", "").strip()


def split_ids(value: str) -> List[str]:
    raw = [part.strip() for part in value.replace("\n", ",").split(",")]
    return [normalize_customer_id(part) for part in raw if part]


def read_customer_ids(env: Dict[str, str]) -> List[str]:
    keys = [
        "GOOGLE_ADS_CUSTOMER_IDS",
        "GOOGLE_ADS_CUSTOMER_ID",
        "GOOGLE_ADS_CUSTOMER_ID_LIST",
    ]
    for key in keys:
        if env.get(key):
            return split_ids(env[key])
    return []


def build_google_ads_client(env: Dict[str, str]) -> GoogleAdsClient:
    required = [
        "GOOGLE_ADS_DEVELOPER_TOKEN",
        "GOOGLE_ADS_CLIENT_ID",
        "GOOGLE_ADS_CLIENT_SECRET",
        "GOOGLE_ADS_REFRESH_TOKEN",
    ]
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise RuntimeError(f"Missing Google Ads env vars: {', '.join(missing)}")

    config = {
        "developer_token": env["GOOGLE_ADS_DEVELOPER_TOKEN"],
        "client_id": env["GOOGLE_ADS_CLIENT_ID"],
        "client_secret": env["GOOGLE_ADS_CLIENT_SECRET"],
        "refresh_token": env["GOOGLE_ADS_REFRESH_TOKEN"],
    }

    login_customer_id = env.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID")
    if login_customer_id:
        config["login_customer_id"] = int(
            normalize_customer_id(login_customer_id)
        )

    api_version = env.get("GOOGLE_ADS_API_VERSION", "v17")
    return GoogleAdsClient.load_from_dict(config, version=api_version)


def fetch_call_view_fields(client: GoogleAdsClient) -> List[str]:
    service = client.get_service("GoogleAdsFieldService")
    query = (
        "SELECT name, selectable "
        "FROM google_ads_field "
        "WHERE name LIKE 'call_view.%' AND selectable = true"
    )
    fields: List[str] = []
    try:
        for row in service.search(query=query):
            fields.append(row.google_ads_field.name)
    except Exception as exc:
        print(f"Warning: failed to fetch call_view fields: {exc}", file=sys.stderr)

    if not fields:
        fields = [
            "call_view.resource_name",
            "call_view.caller_number",
            "call_view.call_duration_seconds",
            "call_view.start_call_date_time",
            "call_view.end_call_date_time",
            "call_view.call_status",
            "call_view.call_tracking_display_location",
            "call_view.call_tracking_source",
            "call_view.call_tracking_url",
        ]

    base_fields = ["customer.id", "customer.descriptive_name", "segments.date"]
    ordered: List[str] = []
    for field in base_fields + sorted(fields):
        if field not in ordered:
            ordered.append(field)
    return ordered


def build_gaql(fields: Iterable[str], start_date: date, end_date: date) -> str:
    select_clause = ", ".join(fields)
    return (
        "SELECT "
        + select_clause
        + " FROM call_view "
        + f"WHERE segments.date BETWEEN '{start_date}' AND '{end_date}'"
    )


def iter_call_view_rows(
    client: GoogleAdsClient,
    customer_id: str,
    query: str,
    page_size: int,
):
    service = client.get_service("GoogleAdsService")
    response = service.search(
        customer_id=customer_id,
        query=query,
        page_size=page_size,
    )
    for row in response:
        yield row


def build_fieldnames(rows: Iterable[Dict[str, Any]]) -> List[str]:
    fieldnames: List[str] = []
    for row in rows:
        for key in row.keys():
            if key not in fieldnames:
                fieldnames.append(key)
    return fieldnames


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export Google Ads call view report to CSV."
    )
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", default=DEFAULT_END_DATE)
    parser.add_argument("--output", default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    args = parser.parse_args()

    load_dotenv()
    env = dict(os.environ)

    customer_ids = read_customer_ids(env)
    if not customer_ids:
        print(
            "Missing GOOGLE_ADS_CUSTOMER_ID(S) in .env.",
            file=sys.stderr,
        )
        return 1

    start_date = parse_date(args.start_date)
    end_date = parse_date(args.end_date)

    try:
        client = build_google_ads_client(env)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    fields = fetch_call_view_fields(client)
    query = build_gaql(fields, start_date, end_date)

    all_rows: List[Dict[str, Any]] = []
    for customer_id in customer_ids:
        try:
            for row in iter_call_view_rows(
                client=client,
                customer_id=customer_id,
                query=query,
                page_size=args.page_size,
            ):
                row_dict = MessageToDict(
                    row._pb, preserving_proto_field_name=True
                )
                flattened = flatten_json(row_dict)
                flattened.setdefault("customer_id", customer_id)
                all_rows.append(flattened)
        except GoogleAdsException as exc:
            print(
                f"Google Ads API error for {customer_id}: {exc.failure}",
                file=sys.stderr,
            )
            return 1

    output_path = args.output
    output_dir = os.path.dirname(output_path) or "."
    os.makedirs(output_dir, exist_ok=True)

    if not all_rows:
        open(output_path, "w", encoding="utf-8").close()
        print(f"No records found. Created empty file at {output_path}.")
        return 0

    fieldnames = build_fieldnames(all_rows)
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Wrote {len(all_rows)} records to {output_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
