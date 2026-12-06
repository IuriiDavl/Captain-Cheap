from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from tests.helpers import NOW, offer


def collection(*offers):
    from src.models import CollectionResult
    return CollectionResult([], list(offers), {}, {})


def test_daily_minima_survive_reopen_and_duplicates_are_compacted(tmp_path):
    from src.database import Database
    path = tmp_path / 'flights.db'
    db = Database(path)
    db.save_collection('a', collection(offer()))
    db.save_collection('b', collection(offer(), offer(key='other', price=Decimal('12000'))))
    db.close()
    db = Database(path)
    rows = db.connection.execute('SELECT price_kopecks FROM price_history').fetchall()
    assert [row[0] for row in rows] == [1000000]
    db.close()


def test_transaction_rolls_back_on_invalid_offer(tmp_path):
    from src.database import Database
    db = Database(tmp_path / 'flights.db')
    with pytest.raises(Exception):
        db.save_collection('a', collection(offer(), offer(key='bad', price=Decimal('NaN'))))
    assert db.connection.execute('SELECT count(*) FROM price_history').fetchone()[0] == 0
    db.close()


def test_prune_removes_old_history_but_keeps_current_delivery(tmp_path):
    from src.database import Database
    from src.models import DeliveryResult
    db = Database(tmp_path / 'flights.db')
    db.save_collection('a', collection(offer(observed_at=NOW-timedelta(days=181))))
    db.record_delivery('event', 'fare', {'target'}, Decimal('10000'), DeliveryResult(True), NOW,
                       expires_on=offer().departure_date)
    db.prune(NOW)
    assert db.connection.execute('SELECT count(*) FROM price_history').fetchone()[0] == 0
    assert db.last_sent_price('fare') == 10000
    db.close()


def test_archiving_old_cards_preserves_comparable_daily_prices(tmp_path):
    from src.database import Database
    from src.comparison import comparison_key
    from src.config import local_today
    db=Database(tmp_path/'flights.db')
    for days in range(1,11):
        observed=NOW-timedelta(days=days)
        historical=offer(observed_at=observed,departure_date=local_today(observed,'Asia/Novosibirsk')+timedelta(days=4))
        db.save_collection(str(days),collection(historical))
    key=comparison_key(offer(),local_today(NOW,'Asia/Novosibirsk'))
    before=db.history_daily_minima(key,local_today(NOW,'Asia/Novosibirsk'),90)
    assert len(before)==10
    db.prune(NOW)
    assert db.connection.execute('SELECT count(*) FROM price_history').fetchone()[0]==0
    assert db.history_daily_minima(key,local_today(NOW,'Asia/Novosibirsk'),90)==before
    assert db.connection.execute('SELECT count(*) FROM daily_minima').fetchone()[0]==10
    db.close()


def test_later_outage_does_not_replace_successful_comparable_snapshot(tmp_path):
    from src.database import Database
    from src.models import DailySnapshot
    from datetime import date
    db=Database(tmp_path/'flights.db')
    db.save_snapshots([DailySnapshot('rule',date(2026,12,6),'ok',offer())])
    db.save_snapshots([DailySnapshot('rule',date(2026,12,6),'error',None)])
    previous=db.previous_snapshots('rule',date(2026,12,7))
    assert previous is not None and previous.offer.price==10000
    db.close()
