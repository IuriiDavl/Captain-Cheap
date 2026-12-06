from datetime import date
from decimal import Decimal

from tests.helpers import NOW, offer


def rule(**changes):
    from src.models import WatchRule
    values = dict(origin='OVB', destination='BKK', name='Бангкок', max_price=Decimal('5000'),
                  days_ahead=180, trip_type='one_way', max_stops=1)
    values.update(changes)
    return WatchRule(**values)


def test_hot_window_crosses_year_and_excludes_day_30():
    from src.collector import build_queries
    from src.models import AppConfig
    queries = build_queries(AppConfig(), [], date(2026, 12, 6))
    prices = [q for q in queries if q.kind == 'prices']
    assert len(prices) == 120
    assert min(q.start for q in prices) == date(2026, 12, 6)
    assert max(q.end_exclusive for q in prices) == date(2027, 1, 5)
    assert all(q.unique and q.destination is None for q in prices)


def test_filters_apply_per_rule_and_missing_stops_do_not_pass():
    from src.collector import matches_rule
    assert matches_rule(offer(), rule(), date(2026, 12, 6))
    assert not matches_rule(offer(stops=None), rule(), date(2026, 12, 6))
    assert not matches_rule(offer(stops=2), rule(), date(2026, 12, 6))
    rt = offer(trip_type='round_trip', return_date=date(2027, 2, 1), return_stops=2)
    assert not matches_rule(rt, rule(trip_type='round_trip'), date(2026, 12, 6))
    assert matches_rule(rt, rule(trip_type='round_trip', max_stops=2), date(2026, 12, 6))


def test_watchlist_runs_without_specials_and_over_target_prices_are_saved():
    from src.collector import build_queries, collect
    from src.models import AppConfig, QueryResult
    queries = build_queries(AppConfig(hot_enabled=False), [rule()], date(2026, 12, 6))
    assert len(queries) == 1
    class Client:
        def fetch(self, query, now):
            return QueryResult(query, [offer()])
    result = collect(Client(), queries, [rule()], NOW)
    assert len(result.offers) == 1
    assert result.offers[0].price == 10000
    assert result.rule_offers[rule().rule_id] == ['fare']


def test_duplicate_modes_save_one_observation_and_keep_special():
    from src.collector import collect
    from src.models import QueryResult, SearchQuery
    q = SearchQuery('OVB', 'BKK', 'one_way', date(2026, 12, 6), date(2027, 1, 5))
    class Client:
        def fetch(self, query, now):
            return QueryResult(query, [offer(is_special=query.kind == 'specials')])
    from dataclasses import replace
    result = collect(Client(), [q, replace(q, kind='specials')], [rule()], NOW)
    assert len(result.offers) == 1
    assert result.offers[0].is_special


def test_bax_error_does_not_stop_ovb_and_rule_status_uses_own_query():
    from src.collector import collect
    from src.models import QueryResult, SearchQuery
    q = SearchQuery('OVB', 'BKK', 'one_way', date(2026, 12, 6), date(2027, 1, 5))
    from dataclasses import replace
    class Client:
        def fetch(self, query, now):
            if query.origin == 'BAX':
                return QueryResult(query, status='error', errors=['network_error'])
            return QueryResult(query, [offer()])
    rules = [rule(days_ahead=30), rule(origin='BAX', days_ahead=30)]
    result = collect(Client(), [replace(q, origin='BAX'), q], rules, NOW)
    assert len(result.offers) == 1
    assert result.rule_status[rules[0].rule_id] == 'ok'
    assert result.rule_status[rules[1].rule_id] == 'error'


def test_return_may_be_outside_hot_window():
    from src.collector import collect
    from src.models import QueryResult, SearchQuery
    q = SearchQuery('OVB', None, 'round_trip', date(2026, 12, 6), date(2027, 1, 5), unique=True)
    class Client:
        def fetch(self, query, now):
            return QueryResult(query, [offer(trip_type='round_trip', return_date=date(2027, 2, 1))])
    assert len(collect(Client(), [q], [], NOW).offers) == 1
