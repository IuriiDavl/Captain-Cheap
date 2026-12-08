from pathlib import Path

from tests.helpers import NOW, offer


def test_dry_run_saves_database_without_telegram(tmp_path, tracker_files):
    from main import run_once
    from src.models import QueryResult
    class Client:
        def fetch(self, query, now):
            return QueryResult(query, [offer()] if query.origin == 'OVB' else [])
    cfg = tmp_path / 'config.yaml'
    cfg.write_text('hot_deals:\n  enabled: false\n', encoding='utf-8')
    assert run_once(NOW, True, config_path=cfg, watchlist_path=tracker_files['watchlist_path'], database_path=tmp_path/'flights.db', client=Client(), clock=lambda:NOW) == 0
    assert (tmp_path/'flights.db').exists()


def test_full_source_failure_is_nonzero_but_saves_run_status(tmp_path, tracker_files):
    from main import run_once
    from src.models import QueryResult
    import sqlite3
    class Client:
        def fetch(self, query, now):
            return QueryResult(query, status='error', errors=['network_error'])
    cfg = tmp_path / 'config.yaml'
    cfg.write_text('hot_deals:\n  enabled: false\n', encoding='utf-8')
    path = tmp_path/'flights.db'
    assert run_once(NOW, True, config_path=cfg, watchlist_path=tracker_files['watchlist_path'], database_path=path, client=Client(), clock=lambda:NOW) == 1
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT status FROM run_logs').fetchone()[0] == 'error'


def test_telegram_delivery_budget_starts_after_collection(tmp_path, monkeypatch, tracker_files):
    import main
    from src.models import DeliveryResult, QueryResult
    source_state = {'collected': False}
    class Client:
        def fetch(self, query, now):
            source_state['collected'] = True
            return QueryResult(query)
    class Telegram:
        def __init__(self,*args,**kwargs):
            assert source_state['collected'], 'Telegram delivery budget started before collection'
        def send_text(self,text): return DeliveryResult(True)
    monkeypatch.setattr(main,'load_secrets',lambda:{'AVIASALES_TOKEN':'x','TELEGRAM_BOT_TOKEN':'x','TELEGRAM_CHAT_ID':'x'})
    monkeypatch.setattr(main,'TelegramClient',Telegram)
    cfg=tmp_path/'config.yaml'
    cfg.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    assert main.run_once(NOW,False,config_path=cfg,watchlist_path=tracker_files['watchlist_path'],database_path=tmp_path/'flights.db',client=Client(),clock=lambda:NOW)==0


def test_workflow_rejects_noncanonical_state_before_collection(tmp_path, tracker_files):
    from main import run_once
    class Client:
        def fetch(self,*args): raise AssertionError('Network must not run with an unsaved state path')
    assert run_once(NOW,True,**tracker_files,client=Client(),require_canonical_database=True,clock=lambda:NOW)==2


def test_summary_precedes_many_alerts_and_uses_remaining_budget(tmp_path,monkeypatch,tracker_files):
    import main
    from src.models import DeliveryResult, QueryResult
    from decimal import Decimal
    captured={}
    class Source:
        def fetch(self,query,now):
            from dataclasses import replace
            offers=[replace(offer(),key=f'fare-{i}',price=Decimal(10000+i)) for i in range(154)] if query.origin=='OVB' else []
            return QueryResult(query,offers)
    class Telegram:
        def __init__(self,*args,**kwargs):
            captured['budget']=kwargs['max_seconds']; captured['texts']=[]
        def send_text(self,text): captured['texts'].append(text); return DeliveryResult(True)
    monkeypatch.setattr(main,'load_secrets',lambda:{'AVIASALES_TOKEN':'x','TELEGRAM_BOT_TOKEN':'x','TELEGRAM_CHAT_ID':'x'})
    monkeypatch.setattr(main,'TelegramClient',Telegram)
    assert main.run_once(NOW,False,**tracker_files,client=Source(),clock=lambda:NOW)==0
    assert captured['budget']>180
    assert 'Ежедневная сводка' in captured['texts'][0]
    assert len(captured['texts'])==3  # summary + two cheapest, including target alerts


def test_invalid_source_rows_warn_but_do_not_fail_healthy_collection(tmp_path, tracker_files, capsys):
    import main
    from src.models import QueryResult
    import sqlite3
    class Source:
        def fetch(self, query, now):
            return QueryResult(query, [offer()], status='partial', errors=['invalid_offer'])
    assert main.run_once(NOW, True, **tracker_files, client=Source(), clock=lambda:NOW) == 0
    assert '::warning::' in capsys.readouterr().out
    with sqlite3.connect(tracker_files['database_path']) as db:
        assert db.execute('SELECT status FROM run_logs').fetchone()[0] == 'degraded'


def test_partial_transport_failure_and_all_invalid_rows_still_fail(tracker_files):
    import main
    from src.models import QueryResult
    for errors, offers in [(['network_error', 'invalid_offer'], [offer()]),
                           (['pagination_truncated'], [offer()]),
                           (['invalid_offer'], [])]:
        class Source:
            def fetch(self, query, now):
                return QueryResult(query, offers, status='partial', errors=errors)
        assert main.run_once(NOW, True, **tracker_files, client=Source(), clock=lambda:NOW) == 1
