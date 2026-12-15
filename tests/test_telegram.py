from decimal import Decimal

from tests.helpers import NOW, Session, offer, response


def test_format_shows_available_fields_and_cache_warning():
    from src.models import Signal
    from src.telegram import format_offer
    text = format_offer(Signal(offer(), {'target'}), 'Asia/Novosibirsk')
    assert 'OVB' in text and 'BKK' in text and '10 000' in text
    assert '19:00' in text
    assert 'Цена кешированная и может измениться.' in text
    assert 'https://www.aviasales.ru/' in text
    assert 'Историческая медиана' not in text


def test_round_trip_shows_both_dates_and_unknown_stops():
    from datetime import date
    from src.models import Signal
    from src.telegram import format_offer
    text = format_offer(Signal(offer(trip_type='round_trip', return_date=date(2027,1,1), stops=None,return_stops=None), {'special'}), 'Asia/Novosibirsk')
    assert '10 декабря 2026' in text and '1 января 2027' in text
    assert 'не указаны' in text


def test_unicode_messages_split_without_losing_text():
    from src.telegram import split_text
    text = ('Строка 🔥\n' * 1000) + 'x'*5000
    parts = split_text(text)
    assert ''.join(parts) == text
    assert all(len(p.encode('utf-16-le'))//2 <= 3500 for p in parts)


def test_telegram_token_never_reaches_errors():
    import requests
    from src.telegram import TelegramClient
    session = Session(*[requests.Timeout('123:private') for _ in range(3)])
    client = TelegramClient('123:private', 'private-chat', session=session, sleep=lambda _:None, interval=0)
    result = client.send_text('Hello')
    assert not result.success
    assert '123:private' not in str(result) and 'private-chat' not in str(result)


def test_telegram_api_failure_even_with_http_200_is_failure():
    from src.telegram import TelegramClient
    client = TelegramClient('token', 'chat', session=Session(response(payload={'ok':False,'description':'private'})),sleep=lambda _:None,interval=0)
    assert not client.send_text('Hello').success


def test_telegram_retry_after_from_json_is_respected():
    from src.telegram import TelegramClient
    waits = []
    session = Session(response(429, {'ok':False, 'parameters': {'retry_after': 2}}), response(payload={'ok':True,'result':{}}))
    client = TelegramClient('token','chat',session=session,sleep=waits.append,interval=0)
    assert client.send_text('Hello').success
    assert 2 in waits


def test_long_links_are_hidden_and_offsets_account_for_emoji():
    from src.telegram import TelegramClient
    url = 'https://www.aviasales.ru/search/test?x=1&long=' + 'a'*5000
    session = Session(response(payload={'ok': True}))
    client = TelegramClient('token', 'chat', session=session, interval=0)
    assert client.send_text('🔥 Цена\nПроверить цену: '+url).success
    payload = session.calls[0][2]['json']
    assert url not in payload['text']
    assert len(session.calls) == 1
    entity = payload['entities'][0]
    assert entity['type'] == 'text_link' and entity['url'] == url
    encoded = payload['text'].encode('utf-16-le')
    assert encoded[entity['offset']*2:(entity['offset']+entity['length'])*2].decode('utf-16-le') == 'Проверить цену'


def test_link_labels_are_not_split_at_message_boundary():
    from src.telegram import linked_parts
    url = 'https://www.aviasales.ru/search/test'
    parts = linked_parts('🔥'*1748 + url + '\n' + url)
    assert len(parts) == 2
    assert ''.join(text for text, _ in parts) == '🔥'*1748 + 'Проверить цену\nПроверить цену'
    assert sum(len(entities) for _, entities in parts) == 2
    for text, entities in parts:
        encoded = text.encode('utf-16-le')
        assert len(encoded)//2 <= 3500
        for entity in entities:
            assert encoded[entity['offset']*2:(entity['offset']+entity['length'])*2].decode('utf-16-le') == 'Проверить цену'


def test_optional_pages_button():
    from src.telegram import TelegramClient
    session = Session(*[response(payload={'ok': True}) for _ in range(3)])
    tg = TelegramClient('token', 'chat', session=session, interval=0)
    assert tg.send_text('Hello').success
    url = 'https://example.github.io/Captain-Cheap/'
    assert tg.send_text('a'*3800, page_url=url).success
    messages = [call[2]['json'] for call in session.calls]
    assert all('reply_markup' not in m for m in messages[:-1])
    assert messages[-1]['reply_markup']['inline_keyboard'] == [[{'text': 'Все направления', 'url': url}]]


def test_recipient_list_sends_only_to_unique_configured_ids():
    from src.telegram import TelegramClient
    session = Session(*[response(payload={'ok': True}) for _ in range(2)])
    tg = TelegramClient('token', '123,777621638,123', session=session, interval=0)
    assert tg.send_text('Hello').success
    assert [call[2]['json']['chat_id'] for call in session.calls] == ['123', '777621638']


def test_recipient_failure_does_not_stop_other_recipients():
    from src.telegram import TelegramClient
    session = Session(response(payload={'ok': False}), response(payload={'ok': True}))
    tg = TelegramClient('token', '123,777621638', session=session, interval=0)
    assert not tg.send_text('Hello').success
    assert len(session.calls) == 2
