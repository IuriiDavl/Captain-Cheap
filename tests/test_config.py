from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest


def load_module():
    from src.config import load_config, load_watchlist, local_today
    return load_config, load_watchlist, local_today


HEADER = 'enabled,origin,destination,name,max_price,days_ahead,trip_type,max_stops\n'


def test_all_expands_to_ovb_and_bax(tmp_path):
    _, load_watchlist, _ = load_module()
    p = tmp_path / 'watch.csv'
    p.write_text(HEADER + '1,ALL,BKK,Бангкок,25000,180,one_way,1\n', encoding='utf-8')
    result = load_watchlist(p, max_horizon_days=180)
    assert {r.origin for r in result.rules} == {'OVB', 'BAX'}
    assert all(r.max_price == Decimal('25000') for r in result.rules)
    assert len({r.rule_id for r in result.rules}) == 2


def test_invalid_row_does_not_hide_valid_rows(tmp_path):
    _, load_watchlist, _ = load_module()
    p = tmp_path / 'watch.csv'
    p.write_text(HEADER + '1,OVB,BKK,Bangkok,nope,180,one_way,1\n1,BAX,MOW,Moscow,8000,30,one_way,0\n', encoding='utf-8')
    result = load_watchlist(p)
    assert len(result.rules) == 1
    assert result.rules[0].origin == 'BAX'
    assert '2' in result.errors[0]
    assert 'nope' not in result.errors[0]  # log field name, not arbitrary supplied data


def test_blank_optional_fields_are_none(tmp_path):
    _, load_watchlist, _ = load_module()
    p = tmp_path / 'watch.csv'
    p.write_text(HEADER + '1,OVB,BKK,Bangkok,,30,one_way,\n', encoding='utf-8')
    result = load_watchlist(p)
    assert result.rules[0].max_price is None
    assert result.rules[0].max_stops is None


def test_disabled_and_identical_rows_do_not_create_extra_rules(tmp_path):
    _, load_watchlist, _ = load_module()
    p = tmp_path / 'watch.csv'
    row = '1,OVB,BKK,Bangkok,25000,180,one_way,1\n'
    p.write_text(HEADER + row + row + '0,ALL,DXB,Dubai,20000,90,one_way,1\n', encoding='utf-8')
    assert len(load_watchlist(p).rules) == 1


@pytest.mark.parametrize('bad', ['181', '0', '-1', '1.5'])
def test_rejects_unsupported_horizon(tmp_path, bad):
    _, load_watchlist, _ = load_module()
    p = tmp_path / 'watch.csv'
    p.write_text(HEADER + f'1,OVB,BKK,Bangkok,25000,{bad},one_way,1\n', encoding='utf-8')
    result = load_watchlist(p)
    assert not result.rules
    assert result.errors


def test_local_today_at_utc_boundary():
    _, _, local_today = load_module()
    assert local_today(datetime(2026, 12, 31, 18, tzinfo=timezone.utc), 'Asia/Novosibirsk').isoformat() == '2027-01-01'


def test_bad_global_config_and_csv_header_fail(tmp_path):
    load_config, load_watchlist, _ = load_module()
    p = tmp_path / 'bad.yaml'
    p.write_text('currency: usd\n', encoding='utf-8')
    with pytest.raises(ValueError):
        load_config(p)
    p.write_text('hello,world\n', encoding='utf-8')
    with pytest.raises(ValueError):
        load_watchlist(p)


def test_yaml_defaults_and_fixed_watchlist(tracker_files):
    load_config, load_watchlist, _ = load_module()
    c = load_config(tracker_files['config_path'])
    assert c.discount_percent == Decimal('30')
    assert c.repeat_price_drop_percent == Decimal('5')
    assert c.timezone == 'Asia/Novosibirsk'
    assert len(load_watchlist(tracker_files['watchlist_path']).rules) == 2


def test_categories_preserve_history(tmp_path):
    _, load_watchlist, _ = load_module()
    p = tmp_path / 'watch.csv'
    row = '1,ALL,BKK,Bangkok,25000,180,one_way,1'
    p.write_text(HEADER + row, encoding='utf-8')
    old = load_watchlist(p).rules
    p.write_text(HEADER.strip() + ',region,priority\n' + row + ',asia,main', encoding='utf-8')
    new = load_watchlist(p).rules
    assert [(r.region, r.priority) for r in new] == [('asia', 'main')] * 2
    assert [r.rule_id for r in old] == [r.rule_id for r in new]
