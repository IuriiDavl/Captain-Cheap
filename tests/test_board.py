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
