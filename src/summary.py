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
        best = min(eligible, key=lambda o: (o.price, o.departure_date, o.return_date or o.departure_date, o.key), default=None)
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


def format_digest(rows, day: date, annotations=None) -> str:
    from collections import Counter
    from src.telegram import NAMES, budget_line, itinerary

    counts = Counter(row.budget() for row in rows)
    lines = [f'📋 Ежедневная сводка · {day_text(day)}',
             f"В бюджете {counts['within']} из {len(rows)} · выше {counts['above']}",
             f"Без лимита {counts['unset']} · без полных данных {counts['unknown']}"]
    groups = {}
    for row in rows:
        groups.setdefault((row.rule.destination, row.rule.trip_type), []).append(row)
    if not groups:
        lines.append('Активных избранных направлений нет.')
    for (_, kind), group in groups.items():
        lines.extend(['', group[0].rule.name + (' · туда-обратно' if kind == 'round_trip' else ' · в одну сторону')])
        for row in group:
            city = NAMES.get(row.rule.origin, row.rule.origin)
            if row.status != 'ok':
                msg = {'error': 'данные не получены', 'empty': 'нет предложений в выдаче',
                       'partial': 'неполные данные источника'}[row.status]
                lines.append(f'{city} · {msg}')
                if row.status != 'partial' or not row.offers:
                    continue
            o = row.offers[0]
            lines.extend([f'{city} · {rub(o.price)}', itinerary(o), budget_line(o, row.rule)])
            if annotations and row.rule.rule_id in annotations:
                lines.append(annotations[row.rule.rule_id])
            if row.status == 'ok' and row.previous and row.previous.offer:
                old = row.previous.offer
                delta = o.price - old.price
                change = ('выше на ' if delta > 0 else 'ниже на ') + rub(abs(delta)) if delta else 'без изменений'
                if (old.departure_date, old.return_date) != (o.departure_date, o.return_date):
                    change += ', дата изменилась'
                lines.append(f'Минимум {change} (с {day_text(row.previous.day)})')
            if o.booking_url:
                lines.append(o.booking_url)
    lines.append('Aviasales · за одного человека. Цена кешированная и может измениться.')
    return '\n'.join(lines)
