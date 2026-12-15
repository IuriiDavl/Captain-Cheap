from __future__ import annotations

import argparse
import os
import sqlite3
import uuid
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import dotenv_values

from src.aviasales import AviasalesClient
from src.alerts import dispatch
from src.board import build_board
from src.collector import build_queries, collect
from src.config import load_config, load_watchlist, local_today
from src.database import Database
from src.export import export_board
from src.detector import comparison_key, detect, select_signals
from src.summary import build_snapshots, format_digest, deliver_summary, summary_due
from src.telegram import TelegramClient, deliver_signals, is_sendable, should_notify

ROOT = Path(__file__).resolve().parent


def load_secrets() -> dict[str, str]:
    local = dotenv_values(ROOT / '.env', encoding='utf-8-sig')
    return {key: (os.environ.get(key) or local.get(key) or '').strip()
            for key in ('AVIASALES_TOKEN', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID')}


def run_once(now: datetime, dry_run: bool, *, config_path: Path = ROOT/'config.yaml',
             watchlist_path: Path = ROOT/'watchlist.csv', database_path: Path | None = None,
             client=None, telegram=None, max_requests: int = 400, max_seconds: int = 420,
             clock=None, site_output: Path | None = None, require_canonical_database: bool = False) -> int:
    db = None
    run_id = uuid.uuid4().hex
    started = time.monotonic()
    clock = clock or (lambda: datetime.now(timezone.utc))
    try:
        config = load_config(config_path)
        if database_path is not None:
            config = replace(config, database_path=database_path)
        if require_canonical_database and config.database_path.resolve() != (ROOT/'data/flights.db').resolve():
            raise ValueError('Workflow database must be data/flights.db')
        if site_output is not None:
            protected = (config_path, watchlist_path, config.database_path)
            if site_output.suffix.lower() != '.json' or any(site_output.resolve() == p.resolve() for p in protected):
                raise ValueError('Site output must be a separate JSON file')
        watchlist = load_watchlist(watchlist_path, config)
        for error in watchlist.errors:
            print(error, flush=True)
        secrets = load_secrets()
        if not dry_run and telegram is None:
            if not secrets['TELEGRAM_BOT_TOKEN'] or not secrets['TELEGRAM_CHAT_ID']:
                raise ValueError('Telegram credentials are missing')
        if client is None:
            client = AviasalesClient(requests.Session(), secrets['AVIASALES_TOKEN'],
                                    max_requests=max_requests, max_seconds=max_seconds, clock=clock)
        today = local_today(now, config.timezone)
        queries = build_queries(config, watchlist.rules, today)
        db = Database(config.database_path, config)
        db.start_run(run_id, now)
        print(f'Run {run_id[:8]}: {len(queries)} searches; local date {today}; dry_run={dry_run}', flush=True)
        result = collect(client, queries, watchlist.rules, now)
        db.save_collection(run_id, result)
        history_cache = {}
        signals = []
        for offer in result.offers:
            if not is_sendable(offer, clock()):
                continue
            observation_day = local_today(offer.observed_at,config.timezone)
            key = comparison_key(offer, observation_day)
            cache_key = (key,observation_day)
            if key is not None and cache_key not in history_cache:
                history_cache[cache_key] = db.history_daily_minima(key, observation_day, config.history_window_days)
            signal = detect(offer, watchlist.rules, history_cache.get(cache_key, []), config)
            if signal:
                signals.append(signal)
        previous = [s for rule in watchlist.rules if (s := db.previous_snapshots(rule.rule_id, today)) is not None]
        collected_at = clock()
        rows = build_board(result, watchlist.rules, previous, collected_at)
        all_signals = signals
        signals = select_signals(signals)
        candidates = sum(should_notify(s, db.last_sent_price(s.offer.key), config.repeat_price_drop_percent) for s in signals)
        print(f'Notification candidates: {candidates}', flush=True)
        visible_result = replace(result, offers=[o for o in result.offers if is_sendable(o, collected_at)])
        snapshots = build_snapshots(visible_result, watchlist.rules, today)
        db.save_snapshots(snapshots)
        if not dry_run and telegram is None:
            remaining = max(1,int(540-(time.monotonic()-started)))
            telegram = TelegramClient(secrets['TELEGRAM_BOT_TOKEN'], secrets['TELEGRAM_CHAT_ID'], max_seconds=remaining,
                                      page_url=os.getenv('PAGES_URL'))
        failed = 0
        deferred = []
        sent_days = {today} if db.summary_sent(today) else set()
        source_available = not result.results or any(q.status != 'error' for q in result.results)
        delivery_now = clock()
        digest = ''
        if (not dry_run and config.daily_summary and source_available
                and local_today(delivery_now,config.timezone) == today
                and summary_due(delivery_now,config.timezone,config.daily_summary_hour,sent_days)):
            digest = format_digest(rows, today)
        if not dry_run and config.notification_mode == 'smart':
            sent, alert_failures = dispatch(rows, all_signals, db, telegram, config, clock, False, digest)
        else:
            if digest:
                failed += not deliver_summary(digest, db, telegram, delivery_now).success
            sent, alert_failures = deliver_signals(signals, db, telegram, now, config.repeat_price_drop_percent,
                                                  dry_run, clock=clock, deferred=deferred, rows=rows)
            if not dry_run and config.notification_mode == 'shadow':
                dispatch(rows, all_signals, db, telegram, config, clock, True, digest)
        failed += alert_failures
        bad = sum(q.status != 'ok' for q in result.results)
        all_failed = bool(result.results) and all(q.status == 'error' for q in result.results)
        status = 'error' if all_failed else ('degraded' if bad or failed or deferred or watchlist.errors else 'ok')
        invalid_rows_only = [q for q in result.results
                             if q.status == 'partial' and set(q.errors) == {'invalid_offer'}]
        source_failed = any(q.status != 'ok' and q not in invalid_rows_only for q in result.results)
        # A usable collection with rejected individual rows is a warning, not a failed job.
        source_failed = source_failed or bool(bad and not result.offers)
        if invalid_rows_only:
            print(f'::warning::Invalid source rows skipped in {len(invalid_rows_only)} searches; results remain partial.', flush=True)
        db.prune(now)
        db.finish_run(run_id, status, datetime.now(timezone.utc), watchlist.errors
                      + (['telegram_delivery_failed'] if failed else []) + (['telegram_deferred'] if deferred else []))
        if site_output and not all_failed and not watchlist.errors:
            try:
                export_board(rows, collected_at, site_output, config=config, signals=all_signals, db=db)
            except (OSError, ValueError, sqlite3.Error) as exc:
                print(f'::error::Site export failed: {type(exc).__name__}', flush=True)
                return 1
        print(f'{status}: offers={len(result.offers)}, requests={sum(q.requests_count for q in result.results)}, failed/partial searches={bad}', flush=True)
        print(f'Telegram delivered={sent}, failed={failed}, deferred={len(deferred)}; SQLite closed on exit', flush=True)
        return 1 if source_failed or failed or deferred or watchlist.errors else 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        # Exceptions from HTTP or arbitrary input must not expose credentials in console logs.
        print(f'Run failed: {type(exc).__name__}; check configuration and writable SQLite path', flush=True)
        if db is not None:
            try:
                db.finish_run(run_id, 'error', datetime.now(timezone.utc), ['run_failed'])
            except sqlite3.Error:
                pass
        return 2
    finally:
        if db is not None:
            db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Captain-Cheap hourly flight tracker')
    parser.add_argument('--dry-run', action='store_true', help='Collect and analyze without sending or acknowledging notifications')
    parser.add_argument('--config', type=Path, default=ROOT/'config.yaml')
    parser.add_argument('--watchlist', type=Path, default=ROOT/'watchlist.csv')
    parser.add_argument('--site-output', type=Path, help='Write a public Pages snapshot to this JSON file')
    parser.add_argument('--database', type=Path)
    parser.add_argument('--max-requests', type=int, default=400)
    parser.add_argument('--max-seconds', type=int, default=420)
    parser.add_argument('--require-canonical-database', action='store_true', help='Require data/flights.db before any workflow side effects')
    args = parser.parse_args(argv)
    if not 1 <= args.max_requests <= 1000 or not 1 <= args.max_seconds <= 480:
        parser.error('max-requests must be 1..1000 and max-seconds 1..480')
    return run_once(datetime.now(timezone.utc), args.dry_run, config_path=args.config,
                    watchlist_path=args.watchlist, database_path=args.database,
                    max_requests=args.max_requests, max_seconds=args.max_seconds,
                    site_output=args.site_output, require_canonical_database=args.require_canonical_database)


if __name__ == '__main__':
    raise SystemExit(main())
