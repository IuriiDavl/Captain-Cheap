from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

TripType = Literal['one_way', 'round_trip']


def stable_key(parts: tuple) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class AppConfig:
    origins: tuple[str, ...] = ('OVB', 'BAX')
    currency: str = 'rub'
    timezone: str = 'Asia/Novosibirsk'
    hot_enabled: bool = True
    hot_days: int = 30
    discount_percent: Decimal = Decimal('30')
    history_window_days: int = 90
    min_history_observations: int = 10
    min_history_days: int = 7
    repeat_price_drop_percent: Decimal = Decimal('5')
    earlier_percent: Decimal = Decimal('5')
    earlier_days: int = 7
    preparation_days: int = 3
    notification_mode: str = 'legacy'
    daily_summary: bool = True
    daily_summary_hour: int = 9
    database_path: Path = Path('data/flights.db')
    history_days: int = 180


@dataclass(frozen=True)
class ApiCapabilities:
    max_horizon_days: int = 180
    supports_specials: bool = True


@dataclass(frozen=True)
class WatchRule:
    origin: str
    destination: str
    name: str
    max_price: Decimal | None
    days_ahead: int
    trip_type: TripType
    max_stops: int | None
    region: str = "other"
    priority: str = "other"

    @property
    def rule_id(self) -> str:
        return stable_key((self.origin, self.destination, self.name, self.max_price,
                           self.days_ahead, self.trip_type, self.max_stops))


@dataclass
class WatchlistResult:
    rules: list[WatchRule]
    errors: list[str]


@dataclass(frozen=True)
class Offer:
    key: str
    origin: str
    destination: str
    departure_date: date
    return_date: date | None
    trip_type: TripType
    price: Decimal
    currency: str
    stops: int | None
    return_stops: int | None
    airline: str | None
    booking_url: str | None
    source: str
    is_special: bool
    observed_at: datetime
    source_updated_at: datetime | None = None
    expires_at: datetime | None = None
    departure_at: datetime | None = None
    return_at: datetime | None = None
    flight_number: str | None = None


@dataclass(frozen=True)
class SearchQuery:
    origin: str
    destination: str | None
    trip_type: TripType | None
    start: date
    end_exclusive: date
    kind: Literal['prices', 'specials'] = 'prices'
    direct: bool = False
    unique: bool = False


@dataclass
class QueryResult:
    query: SearchQuery
    offers: list[Offer] = field(default_factory=list)
    status: Literal['ok', 'partial', 'error'] = 'ok'
    requests_count: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class CollectionResult:
    results: list[QueryResult]
    offers: list[Offer]
    rule_offers: dict[str, list[str]]
    rule_status: dict[str, str]


@dataclass
class Signal:
    offer: Offer
    reasons: set[str]
    median: Decimal | None = None
    discount_percent: Decimal | None = None
    observation_days: int = 0
    window_days: int = 90


@dataclass(frozen=True)
class ComparisonKey:
    origin: str
    destination: str
    trip_type: str
    currency: str
    stops: int
    return_stops: int | None
    lead_bucket: int
    duration_bucket: int | None


@dataclass(frozen=True)
class DailyMinimum:
    day: date
    price: Decimal


@dataclass(frozen=True)
class DailySnapshot:
    rule_id: str
    day: date
    status: str
    offer: Offer | None


@dataclass(frozen=True)
class DeliveryResult:
    success: bool
    error: str | None = None
