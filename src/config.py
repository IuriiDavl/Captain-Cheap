from __future__ import annotations

import csv
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from src.models import AppConfig, WatchRule, WatchlistResult

HEADER = 'enabled,origin,destination,name,max_price,days_ahead,trip_type,max_stops'.split(',')


def local_today(now: datetime, timezone: str) -> date:
    if now.tzinfo is None:
        raise ValueError('now must have a timezone')
    return now.astimezone(ZoneInfo(timezone)).date()


def money(text: str) -> Decimal:
    try:
        value = Decimal(str(text))
        if not value.is_finite() or value <= 0 or value != value.quantize(Decimal('.01')):
            raise ValueError('max_price must be positive with at most two decimal places')
        return value
    except InvalidOperation:
        raise ValueError('max_price must be a positive number') from None


def integer(value, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not re.fullmatch(r'\d+', str(value)):
        raise ValueError(f'{name} must be an integer')
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError(f'{name} outside supported range')
    return result


def load_config(path: Path) -> AppConfig:
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8-sig'))
    except (yaml.YAMLError, OSError):
        raise ValueError('Cannot read config.yaml') from None
    if not isinstance(data, dict):
        raise ValueError('config.yaml must contain a mapping')
    hot = data.get('hot_deals', {})
    notifications = data.get('notifications', {})
    database = data.get('database', {})
    if not all(isinstance(part, dict) for part in (hot, notifications, database)):
        raise ValueError('Configuration sections must be mappings')
    if data.get('currency', 'rub') != 'rub' or data.get('origins', ['OVB', 'BAX']) != ['OVB', 'BAX']:
        raise ValueError('MVP supports RUB and origins [OVB, BAX]')
    tz = data.get('timezone', 'Asia/Novosibirsk')
    if tz != 'Asia/Novosibirsk':
        raise ValueError('MVP timezone is Asia/Novosibirsk')
    ZoneInfo(tz)
    flags = (hot.get('enabled', True), notifications.get('daily_summary', True))
    if not all(isinstance(flag, bool) for flag in flags):
        raise ValueError('enabled and daily_summary must be boolean')
    discount = money(str(hot.get('discount_percent', 30)))
    mode = notifications.get('mode', 'legacy')
    if mode not in ('legacy', 'shadow', 'smart'):
        raise ValueError('Invalid notifications.mode')
    repeat = money(str(notifications.get('repeat_price_drop_percent', 5)))
    earlier = money(str(notifications.get('earlier_percent', 5)))
    if earlier > 100 or discount > 100 or repeat > 100:
        raise ValueError('Percentage cannot exceed 100')
    history_window = integer(hot.get('history_window_days', 90), 'history_window_days', 1, 180)
    history_days = integer(database.get('history_days', 180), 'history_days', history_window, 180)
    db_path = database.get('path', 'data/flights.db')
    if not isinstance(db_path, str) or not db_path:
        raise ValueError('database.path must be a path')
    return AppConfig(
        hot_enabled=flags[0], hot_days=integer(hot.get('days_ahead', 30), 'hot_days', 30, 30),
        discount_percent=discount, history_window_days=history_window,
        min_history_observations=integer(hot.get('min_history_observations', 10), 'min_history_observations', 1, 180),
        min_history_days=integer(hot.get('min_history_days', 7), 'min_history_days', 1, 180),
        earlier_percent=earlier,
        earlier_days=integer(notifications.get('earlier_days', 7), 'earlier_days', 1, 180),
        preparation_days=integer(notifications.get('preparation_days', 3), 'preparation_days', 0, 180),
        notification_mode=mode, repeat_price_drop_percent=repeat, daily_summary=flags[1],
        daily_summary_hour=integer(notifications.get('daily_summary_hour', 9), 'daily_summary_hour', 0, 23),
        database_path=Path(db_path), history_days=history_days,
    )


def load_watchlist(path: Path, config: AppConfig | None = None,
                   max_horizon_days: int = 180) -> WatchlistResult:
    rules = {}
    errors = []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames not in (HEADER, HEADER + ['region', 'priority']):
            raise ValueError('watchlist.csv header must match documented fields')
        for line, raw in enumerate(reader, 2):
            try:
                if None in raw or any(v is None for v in raw.values()):
                    raise ValueError('invalid column count')
                row = {k: v.strip() for k, v in raw.items()}
                if row['enabled'] not in ('0', '1'):
                    raise ValueError('enabled must be 0 or 1')
                if row['enabled'] == '0':
                    continue
                if row['origin'] not in ('OVB', 'BAX', 'ALL'):
                    raise ValueError('origin must be OVB, BAX or ALL')
                if not re.fullmatch('[A-Z]{3}', row['destination']):
                    raise ValueError('destination must be an IATA code')
                if not row['name'] or len(row['name']) > 100 or any(ord(ch) < 32 for ch in row['name']):
                    raise ValueError('name must contain 1–100 printable characters')
                if row['trip_type'] not in ('one_way', 'round_trip'):
                    raise ValueError('unsupported trip_type')
                days = integer(row['days_ahead'], 'days_ahead', 1, max_horizon_days)
                stops = integer(row['max_stops'], 'max_stops', 0, 99) if row['max_stops'] else None
                region = row.get('region', 'other')
                priority = row.get('priority', 'other')
                if region not in ('ru', 'near', 'resort', 'asia', 'other'):
                    raise ValueError('invalid region')
                if priority not in ('main', 'tourist', 'rare', 'other'):
                    raise ValueError('invalid priority')
                price = money(row['max_price']) if row['max_price'] else None
                for origin in (('OVB', 'BAX') if row['origin'] == 'ALL' else (row['origin'],)):
                    rule = WatchRule(origin, row['destination'], row['name'], price, days, row['trip_type'], stops,
                                     region, priority)
                    rules[rule.rule_id] = rule
            except ValueError as exc:
                errors.append(f'CSV row {line}: {exc}')
    return WatchlistResult(list(rules.values()), errors)
