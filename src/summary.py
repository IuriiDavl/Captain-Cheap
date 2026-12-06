from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.config import local_today
from src.models import CollectionResult, DailySnapshot, DeliveryResult, WatchRule
from src.telegram import day_text, rub


def build_snapshots(result: CollectionResult, rules: list[WatchRule], day: date) -> list[DailySnapshot]:
    by_key = {o.key: o for o in result.offers}
    snapshots = []
    for rule in rules:
        eligible = [by_key[key] for key in result.rule_offers.get(rule.rule_id, []) if key in by_key]
        best = min(eligible, key=lambda o: o.price, default=None)
        snapshots.append(DailySnapshot(rule.rule_id, day, result.rule_status.get(rule.rule_id,'error'), best))
    return snapshots


def build_summary(current: list[DailySnapshot], previous: list[DailySnapshot],
                  rules: list[WatchRule] | None = None) -> str:
    by_rule = {rule.rule_id: rule for rule in rules or []}
    by_previous = {snapshot.rule_id: snapshot for snapshot in previous}
    lines = ['📋 Ежедневная сводка избранных направлений']
    if not current:
        lines.append('Активных избранных направлений нет.')
    for snapshot in current:
        rule = by_rule.get(snapshot.rule_id)
        if rule:
            kind = 'в одну сторону' if rule.trip_type == 'one_way' else 'туда-обратно'
            lines.extend(['', f'{rule.origin} → {rule.name} ({rule.destination}) · {kind}'])
        else:
            lines.extend(['', snapshot.rule_id[:8]])
        if snapshot.status != 'ok':
            lines.append('данные не получены' if snapshot.status == 'error' else 'неполные данные источника')
            if snapshot.offer:
                lines.append('Минимум неполной выдачи: ' + rub(snapshot.offer.price))
            continue
        if snapshot.offer is None:
            lines.append('Предложений в выдаче не найдено.')
            continue
        o = snapshot.offer
        lines.append('Минимум: ' + rub(o.price) + ' · вылет ' + day_text(o.departure_date))
        if o.return_date:
            lines.append('Обратно: ' + day_text(o.return_date))
        prior = by_previous.get(snapshot.rule_id)
        if prior and prior.offer:
            change = o.price-prior.offer.price
            percentage = change/prior.offer.price*100
            lines.append(f'Изменение с {day_text(prior.day)}: {rub(change)} ({percentage:+.1f}%)')
        else:
            lines.append('нет истории')
        if o.booking_url:
            lines.append(o.booking_url)
    lines.append('\nИсточник: Aviasales. Цена кешированная и может измениться.')
    return '\n'.join(lines)


def summary_due(now: datetime, timezone: str, hour: int, sent_days: set[date]) -> bool:
    local = now.astimezone(ZoneInfo(timezone))
    return local.hour >= hour and local.date() not in sent_days


def deliver_summary(text: str, database, client, now: datetime) -> DeliveryResult:
    day = local_today(now, database.config.timezone)
    if database.summary_sent(day):
        return DeliveryResult(True)
    delivery = client.send_text(text)
    database.record_delivery('summary:'+day.isoformat(), None, {'summary'}, None, delivery, now)
    return delivery
