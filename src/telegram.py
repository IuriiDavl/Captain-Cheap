from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re
from zoneinfo import ZoneInfo

import requests

from src.http import SafeHTTP
from src.models import DeliveryResult, Signal, stable_key

MONTHS = ('', 'января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря')
NAMES = {'OVB': 'Новосибирск', 'BAX': 'Барнаул', 'BKK': 'Бангкок', 'HKT': 'Пхукет',
         'DPS': 'Бали', 'IST': 'Стамбул', 'MOW': 'Москва'}
REASONS = {'earlier': 'Можно улететь раньше', 'initial': 'Первый обзор', 'direct': 'Прямой рейс в бюджете',
           'drop': 'Снижение минимума по направлению', 'dates': 'дата изменилась', 'special': 'Спецпредложение источника', 'discount': 'Сильная скидка',
           'historical_low': 'Исторический минимум', 'target': 'Целевая цена'}


def rub(value: Decimal) -> str:
    text = f'{value:,.2f}'.replace(',', ' ').rstrip('0').rstrip('.')
    return text.replace('.', ',') + ' ₽'


def day_text(day) -> str:
    return f'{day.day} {MONTHS[day.month]} {day.year}'


def budget_line(o, rule):
    if rule.max_price is None:
        return 'Без лимита'
    diff = rule.max_price - o.price
    detail = ('в запасе ' if diff > 0 else 'выше на ') + rub(abs(diff)) if diff else 'ровно в бюджете'
    return f'Лимит {rub(rule.max_price)} · {detail}'


def itinerary(o):
    def stops(n):
        return {None: 'пересадки неизвестны', 0: 'прямой', 1: '1 пересадка'}.get(n, f'пересадки: {n}')
    text = f'{day_text(o.departure_date)} · {stops(o.stops)}'
    if o.return_date:
        text += f'\nОбратно {day_text(o.return_date)} · {stops(o.return_stops)} · ночей: {(o.return_date-o.departure_date).days}'
    return text


def format_alert(row, signal: Signal, timezone: str) -> str:
    text = format_offer(signal, timezone, row.rule)
    if 'earlier' in signal.reasons:
        best, early = row.offers[0], signal.offer
        text += (f'\nРаньше на {(best.departure_date-early.departure_date).days} дн. · '
                 f'доплата {rub(early.price-best.price)}\nМинимум {rub(best.price)} · {itinerary(best)}')
        if best.booking_url:
            text += '\n' + best.booking_url
    return text


def format_offer(signal: Signal, timezone: str, rule=None) -> str:
    o = signal.offer
    destination = rule.name if rule else NAMES.get(o.destination, o.destination)
    lines = [f'🔥 {NAMES.get(o.origin,o.origin)} ({o.origin}) → {destination} ({o.destination}) · {rub(o.price)}', ' · '.join(REASONS[r] for r in sorted(signal.reasons)),
             'Вылет: ' + day_text(o.departure_date)]
    if rule:
        lines.append(budget_line(o, rule))
    if o.trip_type == 'round_trip':
        if o.return_date:
            lines.append('Обратно: ' + day_text(o.return_date) + f' · ночей: {(o.return_date-o.departure_date).days}')
        lines.append('Туда-обратно')
    else:
        lines.append('В одну сторону')
    lines.append('Пересадки: ' + (str(o.stops) if o.stops is not None else 'не указаны'))
    if o.trip_type == 'round_trip':
        lines.append('Пересадки обратно: ' + (str(o.return_stops) if o.return_stops is not None else 'не указаны'))
    if signal.median is not None:
        if signal.observation_days:
            lines.append(f'За {signal.window_days} дней · дней с данными: {signal.observation_days}')
        lines.append('Историческая медиана: ' + rub(signal.median))
    if signal.discount_percent is not None and signal.discount_percent > 0:
        lines.append(f'Ниже медианы на {signal.discount_percent:.1f}%')
    lines.extend(['Источник: Aviasales', f'Найдено: {o.observed_at.astimezone(ZoneInfo(timezone)):%H:%M} (Новосибирск)'])
    if o.booking_url:
        lines.append('Проверить цену: ' + o.booking_url)
    lines.append('Цена кешированная и может измениться.')
    return '\n'.join(lines)


def split_text(text: str, limit: int = 3500) -> list[str]:
    parts = []
    buffer = ''
    units = 0
    for char in text:
        size = len(char.encode('utf-16-le'))//2
        if units + size > limit:
            cut = buffer.rfind('\n')+1
            cut = cut or len(buffer)
            parts.append(buffer[:cut])
            buffer = buffer[cut:]
            units = len(buffer.encode('utf-16-le'))//2
        buffer += char
        units += size
    if buffer:
        parts.append(buffer)
    return parts


def linked_parts(text: str, limit: int = 3500) -> list[tuple[str, list[dict]]]:
    """Hide booking URLs with text_link entities; offsets use Telegram UTF-16 units."""
    parts = []
    buffer = ''
    entities = []
    units = 0

    def append(value, url=None):
        nonlocal buffer, entities, units
        size = len(value.encode('utf-16-le')) // 2
        if units + size > limit:
            parts.append((buffer, entities))
            buffer, entities, units = '', [], 0
        if url:
            entities.append({'type': 'text_link', 'offset': units, 'length': size, 'url': url})
        buffer += value
        units += size

    end = 0
    for match in re.finditer(r'(?:Проверить цену: )?(https://[^\s]+)', text):
        for char in text[end:match.start()]:
            append(char)
        append('Проверить цену', match.group(1))
        end = match.end()
    for char in text[end:]:
        append(char)
    if buffer:
        parts.append((buffer, entities))
    return parts


class TelegramClient:
    def __init__(self, token: str, chat_id: str, *, session=None, page_url=None, **http_options):
        if not token or not chat_id:
            raise ValueError('TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required')
        self._url = f'https://api.telegram.org/bot{token}/sendMessage'
        self._chat_ids = tuple(dict.fromkeys(value.strip() for value in chat_id.split(',') if value.strip()))
        if not self._chat_ids:
            raise ValueError('Telegram recipient list is empty')
        self.page_url = page_url
        http_options.setdefault('interval', 1.05)
        http_options.setdefault('max_seconds', 120)
        self.http = SafeHTTP(session if session is not None else requests.Session(), **http_options)

    def send_text(self, text: str, *, page_url: str | None = None) -> DeliveryResult:
        if not text:
            return DeliveryResult(False, 'empty_message')
        failures = []
        for chat_id in self._chat_ids:
            result = self._send_to(chat_id, text, page_url=page_url)
            if not result.success:
                failures.append(result.error or 'telegram_api_error')
        return DeliveryResult(False, failures[0]) if failures else DeliveryResult(True)

    def _send_to(self, chat_id: str, text: str, *, page_url: str | None = None) -> DeliveryResult:
        parts = linked_parts(text)
        url = page_url or self.page_url
        for index, (part, entities) in enumerate(parts):
            payload = {'chat_id': chat_id, 'text': part, 'entities': entities,
                       'link_preview_options': {'is_disabled': True}}
            if url and re.fullmatch(r'https://[\w.-]+(?:/[^\s]*)?', url) and index == len(parts)-1:
                payload['reply_markup'] = {'inline_keyboard': [[{'text': 'Все направления', 'url': url}]]}
            response = self.http.request('POST', self._url, json=payload)
            if response.error:
                return DeliveryResult(False, response.error)
            if response.payload.get('ok') is not True:
                return DeliveryResult(False, 'telegram_api_error')
        return DeliveryResult(True)

    @property
    def can_send(self) -> bool:
        return self.http.can_request


def should_notify(signal: Signal, last_sent_price: Decimal | None, drop_percent: Decimal) -> bool:
    return bool(signal.reasons) and (last_sent_price is None or signal.offer.price*100 <= last_sent_price*(100-drop_percent))


def is_sendable(offer, now: datetime) -> bool:
    return (offer.departure_date >= now.astimezone(ZoneInfo('Asia/Novosibirsk')).date()
            and (offer.departure_at is None or offer.departure_at > now)
            and (offer.expires_at is None or offer.expires_at > now))


def deliver_signals(signals: list[Signal], database, client: TelegramClient | None, now: datetime,
                    drop_percent: Decimal, dry_run: bool = False, *, clock=None,
                    deferred: list[str] | None = None, rows=()) -> tuple[int, int]:
    sent = failed = 0
    if dry_run:
        return sent, failed
    clock = clock or (lambda: now)
    for signal in signals:
        o = signal.offer
        if not should_notify(signal, database.last_sent_price(o.key), drop_percent):
            continue
        delivery_now = clock()
        if not is_sendable(o, delivery_now):
            continue
        if not getattr(client, 'can_send', True):
            if deferred is not None:
                deferred.append(o.key)
            continue
        row = next((r for r in rows if o in r.offers and ('target' not in signal.reasons or
                    (r.rule.max_price and o.price <= r.rule.max_price))), None)
        delivery = client.send_text(format_offer(signal, 'Asia/Novosibirsk', row.rule if row else None))
        if delivery.error == 'request_budget_exhausted':
            if deferred is not None:
                deferred.append(o.key)
            continue
        database.record_delivery('offer:'+stable_key((o.key,o.price)), o.key, signal.reasons,
                                 o.price, delivery, delivery_now, expires_on=o.departure_date)
        sent += delivery.success
        failed += not delivery.success
    return sent, failed
