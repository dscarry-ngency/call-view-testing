# Marchex CDR Export

## Run the export
1. Ensure `.env` includes:
   - `MARCHEX_API_KEY`
   - `MARCHEX_SUBSCRIPTION_KEY`
   - `MARCHEX_GROUPS` (comma-separated IDs)
2. Install dependencies:
   - `python -m venv .venv`
   - `source .venv/bin/activate`
   - `pip install -r requirements.txt`
3. Run the export:
   - `python scripts/export_marchex_cdr.py`

The default output is `base_data/marchex_cdr.csv` for the date range 2025-12-10
through 2026-01-26. Override with:

`python scripts/export_marchex_cdr.py --start-date 2025-12-10 --end-date 2026-01-26 --output base_data/marchex_cdr.csv`

## Google Ads Call View Export
1. Ensure `.env` includes:
   - `GOOGLE_ADS_CLIENT_ID`
   - `GOOGLE_ADS_CLIENT_SECRET`
   - `GOOGLE_ADS_DEVELOPER_TOKEN`
   - `GOOGLE_ADS_REFRESH_TOKEN`
   - `GOOGLE_ADS_LOGIN_CUSTOMER_ID` (optional)
   - `GOOGLE_ADS_CUSTOMER_ID` or `GOOGLE_ADS_CUSTOMER_IDS` (comma-separated IDs)
2. Run the export:
   - `python scripts/export_google_ads_call_view.py`

The default output is `base_data/google_ads_call_view.csv` for the date range
2025-12-10 through 2026-01-26. Override with:

`python scripts/export_google_ads_call_view.py --start-date 2025-12-10 --end-date 2026-01-26 --output base_data/google_ads_call_view.csv`

## Match Marchex vs Google Ads
Match calls by area code, local start time, and duration. By default it matches
on duration within ±5 seconds, then breaks ties using closest start time (no
time window unless provided).

- `python scripts/match_calls.py`

Outputs:
- `base_data/matched_calls.csv`
- `base_data/unmatched_marchex.csv`
- `base_data/unmatched_google_ads.csv`

Adjust tolerances or input paths:

`python scripts/match_calls.py --duration-tolerance 5 --marchex base_data/marchex_cdr.csv --google base_data/google_ads_call_view.csv`
