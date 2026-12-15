from datetime import timedelta
from decimal import Decimal
from src.models import CollectionResult, WatchRule
from tests.helpers import offer, NOW


def test_all_rules_visible():
    from src.board import build_board
    rules = [WatchRule('OVB', 'BKK', str(i), Decimal(25000) if i else None, 90, 'one_way', 1)
             for i in range(8)]
    data = CollectionResult([], [offer(price=Decimal(25000)), offer(key='old', expires_at=NOW-timedelta(days=1))],
                            {r.rule_id: ['old', 'fare', 'fare'] for r in rules[:-2]},
                            {r.rule_id: 'ok' for r in rules[:-1]})
    rows = build_board(data, rules, [], NOW)
    assert len(rows) == 8 and len(rows[0].offers) == 1
    assert [r.budget() for r in rows[:2]] == ['unset', 'within']
    assert [r.status for r in rows[-2:]] == ['empty', 'error']


def test_changed_departure():
    from src.board import RouteView
    from src.summary import format_digest
    from src.models import DailySnapshot
    rule = WatchRule('OVB', 'IST', 'Стамбул', Decimal(20000), 90, 'one_way', 1)
    prior = DailySnapshot(rule.rule_id, NOW.date(), 'ok', offer(price=Decimal(10714), departure_date=NOW.date()))
    row = RouteView(rule, 'ok', [offer(price=Decimal(9299))], prior)
    text = format_digest([row], NOW.date() + timedelta(days=2))
    assert 'Минимум ниже на 1 415 ₽, дата изменилась' in text
    assert '1 из 1' in text and '10 701 ₽' in text and 'рейс подешевел' not in text

