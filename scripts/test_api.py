"""Bounded feasibility probe. No database, Telegram, or automatic publishing.

Usage: python scripts/test_api.py --mode smoke --output .local/api-smoke.json
       python scripts/test_api.py --mode matrix --max-requests 180
All HTTP authentication uses X-Access-Token, never a URL parameter.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://api.travelpayouts.com/aviasales/v3/'
ENDPOINTS = {'prices_for_dates', 'get_special_offers'}
FIELDS = (
    'origin', 'destination', 'origin_airport', 'destination_airport', 'price',
    'departure_at', 'return_at', 'transfers', 'return_transfers', 'airline',
    'flight_number', 'duration', 'duration_to', 'duration_back', 'link',
    'found_at', 'updated_at', 'expires_at', 'signature', 'search_id', 'id',
)


def load_token(env_path: Path = ROOT / '.env') -> str:
    # Read only this value; do not dump dotenv or mutate the process environment.
    return (os.environ.get('AVIASALES_TOKEN') or
            dotenv_values(env_path, encoding='utf-8-sig').get('AVIASALES_TOKEN') or '').strip()


def redact(value, token: str):
    if isinstance(value, str):
        return value.replace(token, '[REDACTED]') if token else value
    if isinstance(value, list):
        return [redact(item, token) for item in value]
    if isinstance(value, dict):
        return {str(redact(k, token)): redact(v, token) for k, v in value.items()}
    return value


class Probe:
    def __init__(self, token: str, *, session=None, max_requests=180, attempts=3,
                 interval=0.35, sleep=time.sleep, max_seconds=480):
        if not token:
            raise ValueError('AVIASALES_TOKEN is missing; configure .env or environment')
        if max_requests < 1 or attempts < 1:
            raise ValueError('Request budget and attempts must be positive')
        self.token = token
        self.session = session if session is not None else requests.Session()
        self.max_requests = max_requests
        self.attempts = attempts
        self.interval = interval
        self.sleep = sleep
        self.deadline = time.monotonic() + max_seconds
        self.requests_count = 0
        self.auth_failed = False
        self.rate_limited_until = 0.0

    def fetch(self, endpoint: str, params: dict) -> dict:
        if endpoint not in ENDPOINTS or 'token' in params:
            raise ValueError('Only documented diagnostic endpoints and header authentication allowed')
        result = {'endpoint': endpoint, 'params': params.copy(), 'status': 'not_started',
                  'records': [], 'attempts': 0, 'observed_at': datetime.now(timezone.utc).isoformat()}
        for attempt in range(self.attempts):
            if time.monotonic() < self.rate_limited_until:
                result['status'] = 'rate_limited'
                break
            if self.requests_count >= self.max_requests or time.monotonic() >= self.deadline:
                result['status'] = 'budget_exhausted'
                break
            if self.auth_failed:
                result['status'] = 'auth_error'
                break
            self.sleep(self.interval)
            self.requests_count += 1
            result['attempts'] += 1
            wait = 2 ** attempt
            try:
                response = self.session.get(
                    BASE + endpoint, params=params,
                    headers={'X-Access-Token': self.token, 'Accept-Encoding': 'gzip, deflate'},
                    timeout=(5, 20), allow_redirects=False,
                )
            except requests.RequestException:
                # Never serialize the exception: requests exceptions may contain credentials.
                result['status'] = 'network_error'
            else:
                status = response.status_code
                result['http_status'] = status
                result['rate_limits'] = {
                    key: response.headers.get(key) for key in (
                        'X-Rate-Limit', 'X-Rate-Limit-Remaining', 'X-Rate-Limit-Reset')
                }
                if status in (401, 403):
                    self.auth_failed = True
                    result['status'] = 'auth_error'
                    break
                if status == 429:
                    result['status'] = 'rate_limited'
                    retry_after = response.headers.get('Retry-After')
                    if retry_after:
                        try:
                            wait = max(0, float(retry_after))
                        except ValueError:
                            try:
                                wait = max(0, (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds())
                            except (ValueError, TypeError, OverflowError):
                                break  # Unknown delay: do not violate Retry-After by guessing.
                elif status >= 500:
                    result['status'] = 'http_error'
                elif status != 200:
                    result['status'] = 'http_error'
                    break
                else:
                    try:
                        payload = response.json()
                    except ValueError:
                        result['status'] = 'json_error'
                        break
                    if not isinstance(payload, dict):
                        result['status'] = 'schema_error'
                    elif payload.get('success') is False:
                        result['status'] = 'api_error'
                    elif not isinstance(payload.get('data'), list) or not all(isinstance(row, dict) for row in payload['data']):
                        result['status'] = 'schema_error'
                    else:
                        result.update(status='ok', currency=payload.get('currency'),
                                      response_keys=sorted(payload),
                                      record_fields=sorted({key for row in payload['data'] for key in row}),
                                      records=[{key: row[key] for key in FIELDS if key in row} for row in payload['data']])
                    break
            if attempt + 1 == self.attempts:
                if result['status'] == 'rate_limited':
                    self.rate_limited_until = time.monotonic() + wait
                break
            if wait > 30 or time.monotonic() + wait >= self.deadline:
                if result['status'] == 'rate_limited':
                    self.rate_limited_until = time.monotonic() + wait
                break
            self.sleep(wait)
        return redact(result, self.token)


def months_for(today: date, days: int) -> list[str]:
    last = today + timedelta(days=days - 1)
    current = today.replace(day=1)
    months = []
    while current <= last:
        months.append(current.strftime('%Y-%m'))
        current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    return months


def build_matrix(today: date, mode='matrix') -> list[dict]:
    queries = []

    def add(endpoint, label, **params):
        queries.append({'endpoint': endpoint, 'label': label, 'params': params})

    if mode == 'window':
        for origin in ('OVB', 'BAX'):
            for one_way in ('true', 'false'):
                for offset in range(30):
                    add('prices_for_dates', 'window_day', origin=origin,
                        departure_at=(today + timedelta(days=offset)).isoformat(), one_way=one_way,
                        currency='rub', market='ru', unique='true', sorting='price', limit=1000)
        return queries

    if mode == 'coverage':
        next_month = (today.replace(day=28) + timedelta(days=4)).strftime('%Y-%m')
        for origin in ('OVB', 'BAX'):
            for one_way in ('true', 'false'):
                for month in (today.strftime('%Y-%m'), next_month):
                    add('prices_for_dates', 'coverage_month', origin=origin, departure_at=month,
                        one_way=one_way, currency='rub', market='ru', unique='true', sorting='price', limit=1000)
                add('prices_for_dates', 'coverage_day', origin=origin, departure_at=today.isoformat(),
                    one_way=one_way, currency='rub', market='ru', unique='true', sorting='price', limit=1000)
                add('prices_for_dates', 'explicit_page', origin=origin, departure_at=today.strftime('%Y-%m'),
                    one_way=one_way, currency='rub', market='ru', unique='true', sorting='price', limit=1000, page=2)
        return queries

    for origin in ('OVB', 'BAX'):
        add('prices_for_dates', 'smoke', origin=origin, departure_at=today.strftime('%Y-%m'),
            one_way='true', currency='rub', market='ru', unique='false', sorting='price', limit=1000)
        add('get_special_offers', 'specials', origin=origin, currency='rub', market='ru', locale='ru')
    if mode == 'smoke':
        return queries
    queries = [q for q in queries if q['label'] == 'specials']
    for origin in ('OVB', 'BAX'):
        # Current AND next month even when the hot window fits inside this month.
        next_month = (today.replace(day=28) + timedelta(days=4)).strftime('%Y-%m')
        for month in dict.fromkeys([today.strftime('%Y-%m'), next_month, *months_for(today, 30)]):
            for one_way in ('true', 'false'):
                add('prices_for_dates', 'hot_month', origin=origin, departure_at=month,
                    one_way=one_way, currency='rub', market='ru', unique='false', sorting='price', limit=1000)
        # All months needed for 30/90/180 are fetched once, then locally filtered.
        for destination in ('MOW', 'BKK', 'HKT', 'IST'):
            for one_way in ('true', 'false'):
                for month in months_for(today, 180):
                    add('prices_for_dates', 'watchlist_month', origin=origin, destination=destination,
                        departure_at=month, one_way=one_way, currency='rub', market='ru',
                        unique='false', sorting='price', limit=1000)
        for unique in ('true', 'false'):
            add('prices_for_dates', 'unique_probe', origin=origin, departure_at=today.strftime('%Y-%m'),
                one_way='true', currency='rub', market='ru', unique=unique, sorting='price', limit=1000)
        add('prices_for_dates', 'direct_probe', origin=origin, destination='MOW', departure_at=today.strftime('%Y-%m'),
            one_way='false', direct='true', currency='rub', market='ru', sorting='price', limit=1000)
        add('prices_for_dates', 'pagination_probe', origin=origin, departure_at=today.strftime('%Y-%m'),
            one_way='false', unique='false', currency='rub', market='ru', sorting='price', limit=2)
        add('prices_for_dates', 'date_probe', origin=origin, destination='MOW', departure_at=today.isoformat(),
            one_way='true', currency='rub', market='ru', sorting='price', limit=1000)
        add('prices_for_dates', 'repeat_probe', origin=origin, departure_at=today.strftime('%Y-%m'),
            one_way='true', currency='rub', market='ru', unique='false', sorting='price', limit=1000)
    return queries


def fetch_pages(client: Probe, query: dict, max_pages=4) -> list[dict]:
    results = []
    first_page = query['params'].get('page', 1)
    for offset in range(max_pages):
        page = first_page + offset
        params = query['params'].copy()
        if query['endpoint'] == 'prices_for_dates':
            params['page'] = page
        result = client.fetch(query['endpoint'], params)
        result['label'] = query['label']
        results.append(result)
        if result['status'] != 'ok' or query['endpoint'] != 'prices_for_dates':
            break
        if len(result['records']) < params.get('limit', 30):
            break
        if offset + 1 == max_pages:
            result['pagination_truncated'] = True
    return results


def summarize(records: list[dict], today: date) -> dict:
    stats = {'records': len(records), 'invalid_core': 0, 'missing_transfers': 0,
             'missing_return_transfers': 0, 'missing_freshness': 0, 'missing_link': 0,
             'with_return': 0, 'in_30_days': 0, 'in_90_days': 0, 'in_180_days': 0}
    departures = Counter()
    destinations = set()
    for row in records:
        valid = True
        try:
            departure = date.fromisoformat(str(row.get('departure_at', ''))[:10])
            departures[departure.isoformat()] += 1
        except ValueError:
            departure = None
            valid = False
        if not isinstance(row.get('price'), (int, float)) or row['price'] <= 0 or not row.get('origin') or not row.get('destination'):
            valid = False
        stats['invalid_core'] += not valid
        stats['missing_transfers'] += row.get('transfers') is None
        stats['missing_return_transfers'] += bool(row.get('return_at')) and row.get('return_transfers') is None
        stats['missing_freshness'] += not any(row.get(k) for k in ('found_at', 'updated_at', 'expires_at'))
        stats['missing_link'] += not row.get('link')
        stats['with_return'] += bool(row.get('return_at'))
        if row.get('destination'):
            destinations.add(row['destination'])
        if valid:
            for horizon in (30, 90, 180):
                stats[f'in_{horizon}_days'] += today <= departure < today + timedelta(days=horizon)
    return dict(stats, destinations=sorted(destinations), departures=dict(sorted(departures.items())))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('smoke', 'matrix', 'coverage', 'window'), default='smoke')
    parser.add_argument('--output', type=Path, default=ROOT / '.local' / 'api-probe.json')
    parser.add_argument('--max-requests', type=int, default=180)
    args = parser.parse_args(argv)
    # Raw fare details belong only in the ignored local directory until terms are confirmed.
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / '.local').resolve()):
        parser.error('--output must be inside .local/ (unpublished diagnostic data)')
    try:
        token = load_token()
        client = Probe(token, max_requests=args.max_requests)
    except ValueError as exc:
        print(str(exc))
        return 2
    today = (datetime.now(timezone.utc) + timedelta(hours=7)).date()
    matrix = build_matrix(today, args.mode)
    print(f'Plan: {len(matrix)} query groups; hard cap {args.max_requests} HTTP requests including retries; max 480 seconds.', flush=True)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'local_date': today.isoformat(),
              'mode': args.mode, 'planned_queries': len(matrix), 'results': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    for index, query in enumerate(matrix, start=1):
        # Pagination probe is deliberately capped at two pages; not a coverage query.
        results = fetch_pages(client, query, max_pages=2 if query['label'] == 'pagination_probe' else 4)
        for result in results:
            result['stats'] = summarize(result['records'], today)
        report['results'].extend(results)
        report['requests_count'] = client.requests_count
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        output.write_text(json.dumps(redact(report, token), ensure_ascii=False, indent=2), encoding='utf-8')
        status = results[-1]['status']
        count = sum(len(r['records']) for r in results)
        print(f'{index}/{len(matrix)} {query["label"]} {query["params"]["origin"]} '
              f'{query["params"].get("destination", "ALL")} {query["params"].get("departure_at", "")} '
              f'one_way={query["params"].get("one_way", "source")} {status} rows={count}', flush=True)
        if client.auth_failed or status == 'budget_exhausted':
            break
    ok = sum(result['status'] == 'ok' for result in report['results'])
    print(f'Completed {client.requests_count} HTTP requests; {ok}/{len(report["results"])} successful page responses. Saved locally: {output.name}', flush=True)
    complete = all(r['status'] == 'ok' and (not r.get('pagination_truncated') or r['label'] == 'pagination_probe') for r in report['results'])
    return 0 if complete and len(matrix) == index else 1


if __name__ == '__main__':
    raise SystemExit(main())
