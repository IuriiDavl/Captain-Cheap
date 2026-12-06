from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from src.comparison import comparison_key
from src.config import local_today
from src.models import AppConfig, CollectionResult, ComparisonKey, DailyMinimum, DailySnapshot, DeliveryResult, Offer


def encode_offer(offer: Offer) -> str:
    return json.dumps(asdict(offer), ensure_ascii=False, default=str)


def decode_offer(text: str) -> Offer:
    data = json.loads(text)
    for name in ('departure_date', 'return_date'):
        data[name] = date.fromisoformat(data[name]) if data[name] else None
    for name in ('observed_at', 'source_updated_at', 'expires_at', 'departure_at', 'return_at'):
        data[name] = datetime.fromisoformat(data[name]) if data[name] else None
    data['price'] = Decimal(data['price'])
    return Offer(**data)


def group_id(key: ComparisonKey) -> str:
    return json.dumps(asdict(key), sort_keys=True)


class Database:
    def __init__(self, path: Path, config: AppConfig | None = None):
        self.config = config or AppConfig()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.execute('PRAGMA foreign_keys=ON')
        self.connection.execute('PRAGMA journal_mode=DELETE')
        version = self.connection.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            self.connection.close()
            raise ValueError('Unsupported database schema version')
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY, offer_key TEXT NOT NULL, group_key TEXT NOT NULL,
                local_day TEXT NOT NULL, observed_at TEXT NOT NULL, origin TEXT NOT NULL,
                destination TEXT NOT NULL, departure_date TEXT NOT NULL, trip_type TEXT NOT NULL,
                price_kopecks INTEGER NOT NULL CHECK(price_kopecks>0), currency TEXT NOT NULL,
                payload TEXT NOT NULL, UNIQUE(group_key,local_day));
            CREATE INDEX IF NOT EXISTS history_route ON price_history(origin,destination,departure_date);
            CREATE INDEX IF NOT EXISTS history_time ON price_history(local_day);
            CREATE INDEX IF NOT EXISTS history_offer ON price_history(offer_key);
            CREATE TABLE IF NOT EXISTS special_offers (
                offer_key TEXT PRIMARY KEY, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
                last_price INTEGER NOT NULL, expires_on TEXT NOT NULL, source TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY, event_key TEXT NOT NULL UNIQUE, offer_key TEXT,
                event_type TEXT NOT NULL, sent_at TEXT NOT NULL, sent_price INTEGER,
                status TEXT NOT NULL, error TEXT, expires_on TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS notifications_offer ON notifications(offer_key,status,id);
            CREATE TABLE IF NOT EXISTS run_logs (
                run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
                requests_count INTEGER NOT NULL DEFAULT 0, records_count INTEGER NOT NULL DEFAULT 0,
                errors_count INTEGER NOT NULL DEFAULT 0, errors TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS query_runs (
                id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run_logs(run_id),
                query_json TEXT NOT NULL, status TEXT NOT NULL, requests_count INTEGER NOT NULL, errors TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS daily_snapshots (
                rule_id TEXT NOT NULL, local_day TEXT NOT NULL, status TEXT NOT NULL, payload TEXT,
                PRIMARY KEY(rule_id,local_day));
            PRAGMA user_version=1;
        ''')

    def start_run(self, run_id: str, now: datetime) -> None:
        with self.connection:
            self.connection.execute('INSERT OR IGNORE INTO run_logs(run_id,started_at,status) VALUES(?,?,?)',
                                    (run_id, now.isoformat(), 'running'))

    def save_collection(self, run_id: str, result: CollectionResult) -> None:
        now = min((o.observed_at for o in result.offers), default=datetime.now(timezone.utc))
        with self.connection:
            self.connection.execute('INSERT OR IGNORE INTO run_logs(run_id,started_at,status) VALUES(?,?,?)',
                                    (run_id, now.isoformat(), 'running'))
            for offer in result.offers:
                day = local_today(offer.observed_at, self.config.timezone)
                key = comparison_key(offer, day)
                grouping = group_id(key) if key else 'offer:' + offer.key
                price = int(offer.price * 100)
                self.connection.execute('''
                    INSERT INTO price_history(offer_key,group_key,local_day,observed_at,origin,destination,
                        departure_date,trip_type,price_kopecks,currency,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(group_key,local_day) DO UPDATE SET
                        offer_key=excluded.offer_key, observed_at=excluded.observed_at,
                        departure_date=excluded.departure_date, price_kopecks=excluded.price_kopecks,payload=excluded.payload
                    WHERE excluded.price_kopecks<price_history.price_kopecks
                ''', (offer.key, grouping, day.isoformat(), offer.observed_at.isoformat(), offer.origin,
                      offer.destination, offer.departure_date.isoformat(), offer.trip_type, price,
                      offer.currency, encode_offer(offer)))
                if offer.is_special:
                    self.connection.execute('''INSERT INTO special_offers VALUES(?,?,?,?,?,?)
                        ON CONFLICT(offer_key) DO UPDATE SET last_seen_at=excluded.last_seen_at,
                        last_price=excluded.last_price,expires_on=excluded.expires_on''',
                        (offer.key, offer.observed_at.isoformat(), offer.observed_at.isoformat(), price,
                         offer.departure_date.isoformat(), offer.source))
            for query in result.results:
                self.connection.execute('INSERT INTO query_runs(run_id,query_json,status,requests_count,errors) VALUES(?,?,?,?,?)',
                    (run_id, json.dumps(asdict(query.query), default=str), query.status, query.requests_count, ','.join(query.errors)))
            errors = [error for query in result.results for error in query.errors]
            self.connection.execute('UPDATE run_logs SET requests_count=?,records_count=?,errors_count=?,errors=? WHERE run_id=?',
                (sum(q.requests_count for q in result.results), len(result.offers), len(errors), ','.join(sorted(set(errors))), run_id))

    def history_daily_minima(self, key: ComparisonKey, before: date, window_days: int) -> list[DailyMinimum]:
        rows = self.connection.execute('''SELECT local_day,price_kopecks FROM price_history
            WHERE group_key=? AND local_day>=? AND local_day<? ORDER BY local_day''',
            (group_id(key), (before-timedelta(days=window_days)).isoformat(), before.isoformat()))
        return [DailyMinimum(date.fromisoformat(day), Decimal(price)/100) for day, price in rows]

    def last_sent_price(self, offer_key: str) -> Decimal | None:
        row = self.connection.execute('''SELECT sent_price FROM notifications
            WHERE offer_key=? AND status='sent' ORDER BY sent_at DESC,id DESC LIMIT 1''', (offer_key,)).fetchone()
        return Decimal(row[0])/100 if row else None

    def record_delivery(self, event_key: str, offer_key: str | None, reasons: set[str], price: Decimal | None,
                        result: DeliveryResult, now: datetime, expires_on: date | None = None) -> None:
        expires = (expires_on or local_today(now, self.config.timezone)) + timedelta(days=30)
        with self.connection:
            self.connection.execute('''INSERT INTO notifications(event_key,offer_key,event_type,sent_at,sent_price,status,error,expires_on)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(event_key) DO UPDATE SET sent_at=excluded.sent_at,
                sent_price=excluded.sent_price,status=excluded.status,error=excluded.error''',
                (event_key, offer_key, ','.join(sorted(reasons)), now.isoformat(), int(price*100) if price is not None else None,
                 'sent' if result.success else 'failed', result.error, expires.isoformat()))

    def summary_sent(self, day: date) -> bool:
        return self.connection.execute("SELECT 1 FROM notifications WHERE event_key=? AND status='sent'",
                                       ('summary:' + day.isoformat(),)).fetchone() is not None

    def save_snapshots(self, snapshots: list[DailySnapshot]) -> None:
        with self.connection:
            for s in snapshots:
                self.connection.execute('INSERT OR REPLACE INTO daily_snapshots VALUES(?,?,?,?)',
                    (s.rule_id, s.day.isoformat(), s.status, encode_offer(s.offer) if s.offer else None))

    def previous_snapshots(self, rule_id: str, before: date) -> DailySnapshot | None:
        row = self.connection.execute('''SELECT local_day,status,payload FROM daily_snapshots
            WHERE rule_id=? AND local_day<? AND status='ok' ORDER BY local_day DESC LIMIT 1''',
            (rule_id, before.isoformat())).fetchone()
        return DailySnapshot(rule_id, date.fromisoformat(row[0]), row[1], decode_offer(row[2]) if row[2] else None) if row else None

    def finish_run(self, run_id: str, status: str, finished_at: datetime, extra_errors: list[str] | None = None) -> None:
        with self.connection:
            self.connection.execute('UPDATE run_logs SET finished_at=?,status=?,errors_count=errors_count+?,errors=errors||? WHERE run_id=?',
                (finished_at.isoformat(), status, len(extra_errors or []), ',' + ','.join(extra_errors or []), run_id))

    def prune(self, now: datetime) -> None:
        today = local_today(now, self.config.timezone)
        cutoff = (today-timedelta(days=self.config.history_days)).isoformat()
        with self.connection:
            self.connection.execute('DELETE FROM price_history WHERE local_day<?', (cutoff,))
            self.connection.execute('DELETE FROM daily_snapshots WHERE local_day<?', (cutoff,))
            self.connection.execute('DELETE FROM notifications WHERE expires_on<?', (today.isoformat(),))
            self.connection.execute('DELETE FROM special_offers WHERE expires_on<?', ((today-timedelta(days=30)).isoformat(),))
            old_runs = [row[0] for row in self.connection.execute('SELECT run_id FROM run_logs WHERE started_at<?', (cutoff,))]
            for run_id in old_runs:
                self.connection.execute('DELETE FROM query_runs WHERE run_id=?', (run_id,))
                self.connection.execute('DELETE FROM run_logs WHERE run_id=?', (run_id,))

    def close(self) -> None:
        self.connection.close()
