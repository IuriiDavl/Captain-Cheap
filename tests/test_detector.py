from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.helpers import NOW, offer
from tests.test_collector import rule


def history(count=10, price=10000):
    from src.models import DailyMinimum
    return [DailyMinimum(date(2026, 12, 6)-timedelta(days=i+1), Decimal(price)) for i in range(count)]


def detect(price, hist=None, **changes):
    from src.detector import detect as detector
    from src.models import AppConfig
    return detector(offer(price=Decimal(price), **changes), [rule(max_price=None, max_stops=None)], history() if hist is None else hist, AppConfig())


def test_thirty_percent_boundary():
    assert 'discount' in detect(7000).reasons
    assert 'discount' not in detect(7001).reasons


def test_historical_low_is_strict():
    assert 'historical_low' in detect(9999).reasons
    assert detect(10000) is None


def test_target_includes_equality_and_requires_matching_rule():
    from src.detector import detect
    from src.models import AppConfig
    assert detect(offer(price=Decimal('5000')), [rule()], [], AppConfig()).reasons == {'target'}
    assert detect(offer(price=Decimal('5000'), stops=2), [rule()], [], AppConfig()) is None


def test_cold_start_has_no_history_signal():
    assert detect(100, []) is None
    assert detect(100, [], is_special=True).reasons == {'special'}
    assert detect(100, history(9)) is None


def test_current_day_is_excluded_and_hourly_points_are_not_ten_days():
    from src.models import DailyMinimum
    hist = [DailyMinimum(date(2026, 12, 5), Decimal('10000')) for _ in range(24)]
    hist.append(DailyMinimum(date(2026, 12, 6), Decimal('100000')))
    assert detect(100, hist) is None


def test_missing_comparison_fields_disable_history():
    assert detect(100, stops=None) is None
    assert detect(100, stops=None, is_special=True).reasons == {'special'}
    assert detect(100, trip_type='round_trip', return_date=date(2026, 12, 10), return_stops=0) is None


@pytest.mark.parametrize('lead,bucket', [(0,0),(7,0),(8,1),(14,1),(15,2),(29,2),(30,3),(59,3),(60,4),(89,4),(90,5)])
def test_lead_buckets_use_observation_day(lead, bucket):
    from src.detector import comparison_key
    day = date(2026, 12, 6)
    assert comparison_key(offer(departure_date=day+timedelta(days=lead)), day).lead_bucket == bucket


@pytest.mark.parametrize('nights,bucket', [(1,0),(3,0),(4,1),(7,1),(8,2),(14,2),(15,3)])
def test_round_trip_duration_buckets(nights, bucket):
    from src.detector import comparison_key
    departure = date(2026, 12, 10)
    key = comparison_key(offer(trip_type='round_trip', return_date=departure+timedelta(days=nights),return_stops=1),date(2026,12,6))
    assert key.duration_bucket == bucket


def test_airports_stops_and_trip_types_do_not_mix():
    from src.detector import comparison_key
    day = date(2026, 12, 6)
    a = comparison_key(offer(), day)
    assert a != comparison_key(offer(origin='BAX'), day)
    assert a != comparison_key(offer(stops=0), day)
    assert comparison_key(offer(currency='usd'), day) is None


def test_history_is_grouped_at_its_own_day_and_excludes_today(tmp_path):
    from src.database import Database
    from src.detector import comparison_key
    from tests.test_database import collection
    db = Database(tmp_path/'flights.db')
    old = offer(observed_at=NOW-timedelta(days=10), departure_date=date(2026,12,16))
    db.save_collection('old', collection(old))
    key = comparison_key(old, date(2026,11,26))
    assert len(db.history_daily_minima(key, date(2026,12,6),90)) == 1
    assert key.lead_bucket == 2
    assert db.history_daily_minima(comparison_key(offer(),date(2026,12,6)),date(2026,12,6),90) == []
    db.close()
