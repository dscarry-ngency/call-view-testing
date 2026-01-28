#!/usr/bin/env python3
import argparse
import csv
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

MARCHEX_DEFAULT = "base_data/marchex_cdr.csv"
GOOGLE_DEFAULT = "base_data/google_ads_call_view.csv"
MATCHED_DEFAULT = "base_data/matched_calls.csv"
UNMATCHED_MARCHEX_DEFAULT = "base_data/unmatched_marchex.csv"
UNMATCHED_GOOGLE_DEFAULT = "base_data/unmatched_google_ads.csv"


@dataclass(frozen=True)
class MarchexCall:
    row_id: str
    area_code: Optional[str]
    start_time: Optional[datetime]
    duration: Optional[int]
    raw: Dict[str, str]


@dataclass(frozen=True)
class GoogleCall:
    row_id: str
    area_code: Optional[str]
    start_time: Optional[datetime]
    duration: Optional[int]
    raw: Dict[str, str]


def parse_datetime(value: str) -> Optional[datetime]:
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1]
    cleaned = cleaned.replace("T", " ")
    if "." in cleaned:
        cleaned = cleaned.split(".", 1)[0]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def parse_int(value: Optional[str]) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def area_from_number(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if len(digits) >= 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) >= 3:
        return digits[:3]
    return None


def load_marchex(path: Path) -> List[MarchexCall]:
    calls: List[MarchexCall] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            row_id = row.get("id") or row.get("call_id") or ""
            area_code = area_from_number(row.get("caller_number"))
            start_time = parse_datetime(row.get("start_time") or "")
            duration = parse_int(row.get("call_duration"))
            calls.append(
                MarchexCall(
                    row_id=row_id,
                    area_code=area_code,
                    start_time=start_time,
                    duration=duration,
                    raw=row,
                )
            )
    return calls


def load_google(path: Path) -> List[GoogleCall]:
    calls: List[GoogleCall] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            row_id = row.get("call_view.resource_name") or row.get("resource_name") or ""
            area_code = row.get("call_view.caller_area_code") or None
            start_time = parse_datetime(row.get("call_view.start_call_date_time") or "")
            duration = parse_int(row.get("call_view.call_duration_seconds"))
            calls.append(
                GoogleCall(
                    row_id=row_id,
                    area_code=area_code,
                    start_time=start_time,
                    duration=duration,
                    raw=row,
                )
            )
    return calls


def score_pair(
    marchex: MarchexCall, google: GoogleCall
) -> Optional[Tuple[int, int]]:
    if not marchex.start_time or not google.start_time:
        return None
    if marchex.duration is None or google.duration is None:
        return None
    time_diff = abs(int((marchex.start_time - google.start_time).total_seconds()))
    duration_diff = abs(marchex.duration - google.duration)
    return time_diff, duration_diff


def build_candidates(
    marchex_calls: Iterable[MarchexCall],
    google_calls: Iterable[GoogleCall],
    time_tolerance: Optional[int],
    duration_tolerance: int,
) -> List[Tuple[int, int, int, MarchexCall, GoogleCall]]:
    candidates: List[Tuple[int, int, int, MarchexCall, GoogleCall]] = []
    for m_call in marchex_calls:
        for g_call in google_calls:
            scored = score_pair(m_call, g_call)
            if scored is None:
                continue
            time_diff, duration_diff = scored
            if duration_diff <= duration_tolerance and (
                time_tolerance is None or time_diff <= time_tolerance
            ):
                score = duration_diff * 100000 + time_diff
                candidates.append((score, time_diff, duration_diff, m_call, g_call))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates


def match_calls(
    marchex_calls: List[MarchexCall],
    google_calls: List[GoogleCall],
    time_tolerance: Optional[int],
    duration_tolerance: int,
) -> Tuple[
    List[Tuple[MarchexCall, GoogleCall, int, int, int]],
    List[MarchexCall],
    List[GoogleCall],
]:
    candidates = build_candidates(
        marchex_calls, google_calls, time_tolerance, duration_tolerance
    )
    matched_marchex = set()
    matched_google = set()
    matches: List[Tuple[MarchexCall, GoogleCall, int, int, int]] = []

    for score, time_diff, duration_diff, m_call, g_call in candidates:
        if m_call.row_id in matched_marchex or g_call.row_id in matched_google:
            continue
        matched_marchex.add(m_call.row_id)
        matched_google.add(g_call.row_id)
        matches.append((m_call, g_call, score, time_diff, duration_diff))

    unmatched_marchex = [c for c in marchex_calls if c.row_id not in matched_marchex]
    unmatched_google = [c for c in google_calls if c.row_id not in matched_google]
    return matches, unmatched_marchex, unmatched_google


def write_csv(path: Path, rows: List[Dict[str, str]], fieldnames: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Match Marchex calls to Google Ads call view data."
    )
    parser.add_argument("--marchex", default=MARCHEX_DEFAULT)
    parser.add_argument("--google", default=GOOGLE_DEFAULT)
    parser.add_argument("--matched", default=MATCHED_DEFAULT)
    parser.add_argument("--unmatched-marchex", default=UNMATCHED_MARCHEX_DEFAULT)
    parser.add_argument("--unmatched-google", default=UNMATCHED_GOOGLE_DEFAULT)
    parser.add_argument(
        "--time-tolerance",
        type=int,
        default=None,
        help="Optional max time diff in seconds; omitted by default.",
    )
    parser.add_argument("--duration-tolerance", type=int, default=5)
    args = parser.parse_args()

    marchex_calls = load_marchex(Path(args.marchex))
    google_calls = load_google(Path(args.google))

    matches, unmatched_marchex, unmatched_google = match_calls(
        marchex_calls,
        google_calls,
        time_tolerance=args.time_tolerance,
        duration_tolerance=args.duration_tolerance,
    )

    matched_rows: List[Dict[str, str]] = []
    for m_call, g_call, score, time_diff, duration_diff in matches:
        matched_rows.append(
            {
                "match_score": str(score),
                "time_diff_seconds": str(time_diff),
                "duration_diff_seconds": str(duration_diff),
                "area_code": m_call.area_code or "",
                "marchex_id": m_call.row_id,
                "marchex_start_time_utc": m_call.raw.get("start_time_utc", ""),
                "marchex_duration": m_call.raw.get("call_duration", ""),
                "marchex_caller_number": m_call.raw.get("caller_number", ""),
                "google_resource_name": g_call.row_id,
                "google_start_time": g_call.raw.get(
                    "call_view.start_call_date_time", ""
                ),
                "google_duration": g_call.raw.get(
                    "call_view.call_duration_seconds", ""
                ),
                "google_area_code": g_call.raw.get(
                    "call_view.caller_area_code", ""
                ),
            }
        )

    write_csv(
        Path(args.matched),
        matched_rows,
        [
            "match_score",
            "time_diff_seconds",
            "duration_diff_seconds",
            "area_code",
            "marchex_id",
            "marchex_start_time_utc",
            "marchex_duration",
            "marchex_caller_number",
            "google_resource_name",
            "google_start_time",
            "google_duration",
            "google_area_code",
        ],
    )

    unmatched_m_rows = [
        {
            "marchex_id": call.row_id,
            "area_code": call.area_code or "",
            "start_time_utc": call.raw.get("start_time_utc", ""),
            "duration": call.raw.get("call_duration", ""),
            "caller_number": call.raw.get("caller_number", ""),
        }
        for call in unmatched_marchex
    ]
    write_csv(
        Path(args.unmatched_marchex),
        unmatched_m_rows,
        ["marchex_id", "area_code", "start_time_utc", "duration", "caller_number"],
    )

    unmatched_g_rows = [
        {
            "google_resource_name": call.row_id,
            "area_code": call.area_code or "",
            "start_time": call.raw.get("call_view.start_call_date_time", ""),
            "duration": call.raw.get("call_view.call_duration_seconds", ""),
        }
        for call in unmatched_google
    ]
    write_csv(
        Path(args.unmatched_google),
        unmatched_g_rows,
        ["google_resource_name", "area_code", "start_time", "duration"],
    )

    print(f"Matched: {len(matches)}")
    print(f"Unmatched Marchex: {len(unmatched_marchex)}")
    print(f"Unmatched Google: {len(unmatched_google)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
