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
