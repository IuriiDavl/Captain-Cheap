from datetime import date, datetime, timezone
from decimal import Decimal

from tests.helpers import NOW, Session, offer, response
from tests.test_collector import rule


def test_first_run_after_nine_sends_once_and_before_nine_does_not():
    from src.summary import summary_due
    assert not summary_due(datetime(2026,12,6,1,tzinfo=timezone.utc),'Asia/Novosibirsk',9,set())
    assert summary_due(datetime(2026,12,6,2,tzinfo=timezone.utc),'Asia/Novosibirsk',9,set())
    assert not summary_due(NOW,'Asia/Novosibirsk',9,{date(2026,12,6)})


def test_utc_boundary_uses_local_day():
    from src.summary import summary_due
    assert not summary_due(datetime(2026,12,6,18,tzinfo=timezone.utc),'Asia/Novosibirsk',9,{date(2026,12,6)})


def test_error_is_not_empty_inventory_and_no_history_is_explicit():
    from src.models import DailySnapshot
    from src.summary import build_summary
    text = build_summary([DailySnapshot(rule().rule_id,date(2026,12,6),'error',None)],[],[rule()])
    assert 'данные не получены' in text
    assert 'билетов нет' not in text
    text = build_summary([DailySnapshot(rule().rule_id,date(2026,12,6),'ok',offer())],[],[rule()])
    assert 'нет истории' in text and 'OVB' in text and 'BKK' in text


def test_snapshots_use_matching_rule_minimum_even_above_target():
    from src.models import CollectionResult
    from src.summary import build_snapshots
    result = CollectionResult([], [offer()], {rule().rule_id:['fare']}, {rule().rule_id:'ok'})
    snapshots = build_snapshots(result,[rule()],date(2026,12,6))
    assert snapshots[0].offer.price == 10000


def test_changed_rule_has_no_comparable_history(tmp_path):
    from src.database import Database
    from src.models import DailySnapshot
    db=Database(tmp_path/'flights.db')
    db.save_snapshots([DailySnapshot(rule().rule_id,date(2026,12,5),'ok',offer())])
    assert db.previous_snapshots(rule(max_stops=0).rule_id,date(2026,12,6)) is None
    db.close()


def test_failed_multi_chunk_delivery_does_not_mark_day_sent(tmp_path):
    from src.database import Database
    from src.summary import deliver_summary
    from src.telegram import TelegramClient
    db=Database(tmp_path/'flights.db')
    client=TelegramClient('token','chat',session=Session(response(payload={'ok':True}),response(400)),sleep=lambda _:None,interval=0)
    assert not deliver_summary('x'*4000,db,client,NOW).success
    assert not db.summary_sent(date(2026,12,6))
    db.close()


def test_summary_is_acknowledged_only_after_success(tmp_path):
    from src.database import Database
    from src.models import DeliveryResult
    from src.summary import deliver_summary
    class Client:
        def send_text(self,text): return DeliveryResult(True)
    db=Database(tmp_path/'flights.db')
    assert deliver_summary('summary',db,Client(),NOW).success
    assert db.summary_sent(date(2026,12,6))
    db.close()
