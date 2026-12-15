"""Plan one batch per collection. Commit positive transitions only after delivery."""
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from datetime import date

from src.board import RouteView, earlier_option
from src.config import local_today
from src.models import AppConfig, Signal
from src.summary import format_digest
from src.telegram import REASONS, format_alert, is_sendable, linked_parts

HOT = {'special', 'discount', 'historical_low'}


@dataclass
class AlertState:
    within: bool | None = None
    direct: bool | None = None
    baseline: str | None = None
    baseline_dates: list | None = None
    earlier_date: str | None = None
    earlier_price: str | None = None
    seen: dict = field(default_factory=dict)


@dataclass
class AlertEvent:
    row: RouteView
    signal: Signal


def decide(row: RouteView, signals: list[Signal], state: AlertState, config: AppConfig) -> list[AlertEvent]:
    if row.status != 'ok' or not row.offers:
        return []
    best = row.offers[0]
    today = local_today(best.observed_at, config.timezone)
    state.seen = {k: v for k, v in state.seen.items() if date.fromisoformat(v[1]) >= today}
    info = {s.offer.key: s for s in signals}
    events = {}

    def add(o, reason):
        if o.key not in events:
            signal = replace(info.get(o.key, Signal(o, set())), reasons=set())
            events[o.key] = AlertEvent(row, signal)
        events[o.key].signal.reasons.add(reason)

    def cheaper(o, old):
        return o.price * 100 <= Decimal(old) * (100 - config.repeat_price_drop_percent)

    within = row.budget() == 'within'
    direct = next((o for o in row.offers if row.rule.max_price and o.price <= row.rule.max_price
                   and o.stops == 0 and (o.trip_type == 'one_way' or o.return_stops == 0)), None)
    if state.within is None:
        add(best, 'initial')
    elif within and not state.within:
        add(best, 'target')
    elif within and state.baseline and cheaper(best, state.baseline):
        add(best, 'drop')
        if state.baseline_dates and state.baseline_dates != [str(best.departure_date), str(best.return_date)]:
            add(best, 'dates')
    elif not within:
        state.within = False

    if direct:
        if state.direct is not True:
            add(direct, 'direct')
    else:
        state.direct = False

    early = earlier_option(row, today, config)
    if early:
        last = date.fromisoformat(state.earlier_date) if state.earlier_date else None
        if (not last or last < today or (last - early.departure_date).days >= config.earlier_days
                or (last == early.departure_date and cheaper(early, state.earlier_price))):
            add(early, 'earlier')

    for reason in sorted(HOT):
        candidate = next((o for o in row.offers if o.key in info and reason in info[o.key].reasons), None)
        if candidate:
            last = state.seen.get(reason + candidate.key)
            if not last or cheaper(candidate, last[0]):
                add(candidate, reason)
    return list(events.values())


def acknowledge(state: AlertState, event: AlertEvent):
    o = event.signal.offer
    reasons = event.signal.reasons
    if reasons & {'initial', 'target', 'drop'}:
        state.within = event.row.budget() == 'within'
        state.baseline = str(o.price)
        state.baseline_dates = [str(o.departure_date), str(o.return_date)]
    if 'earlier' in reasons:
        state.earlier_date = o.departure_date.isoformat()
        state.earlier_price = str(o.price)
    if 'direct' in reasons:
        state.direct = True
    for reason in reasons & HOT:
        state.seen[reason + o.key] = [str(o.price), o.departure_date.isoformat()]


def dispatch(rows, signals, db, client, config, clock, shadow, digest=''):
    mode = 'shadow' if shadow else 'smart'
    states = {}
    events = []
    now = clock()
    current = []
    for row in rows:
        offers = [o for o in row.offers if is_sendable(o, now)]
        if not offers and row.status == 'ok':
            row = replace(row, status='empty')
        row = replace(row, offers=offers)
        current.append(row)
        key = row.rule.rule_id
        state = states[key] = AlertState(**db.alert_state(mode, key))
        events.extend(decide(row, signals, state, config))
        db.save_alert_state(mode, key, asdict(state))

    # A summary can carry reasons for its own minimum. Other dates need their own links.
    annotations = {}
    covered, extra = [], []
    for event in events:
        if digest and event.signal.offer == event.row.offers[0]:
            annotations[event.row.rule.rule_id] = ' · '.join(REASONS[r] for r in sorted(event.signal.reasons))
            covered.append(event)
        else:
            extra.append(event)
    day = local_today(now, config.timezone)
    text = format_digest(current, day, annotations) if digest else ''
    batches = []
    cards = []
    for event in extra:
        card = format_alert(event.row, event.signal, config.timezone)
        if text and len(linked_parts(text + '\n\n' + card)) > 1:
            batches.append(cards)
            text, cards = '', []
        text += '\n\n' + card
        cards.append((event, card))
    if text:
        batches.append(cards)

    sent = failed = 0
    for index, cards in enumerate(batches):
        now = clock()
        summary = bool(digest and index == 0)
        pending = []
        blocks = []
        if summary:
            # Remove newly expired fares without losing unrelated routes.
            fresh = []
            for row in current:
                offers = [o for o in row.offers if is_sendable(o, now)]
                status = 'empty' if not offers and row.status == 'ok' else row.status
                fresh.append(replace(row, offers=offers, status=status))
            pending = [e for e in covered if is_sendable(e.signal.offer, now)]
            valid = {e.row.rule.rule_id: annotations[e.row.rule.rule_id] for e in pending}
            blocks.append(format_digest(fresh, day, valid))
        for event, card in cards:
            if not is_sendable(event.signal.offer, now):
                continue
            if 'earlier' in event.signal.reasons and not is_sendable(event.row.offers[0], now):
                continue
            pending.append(event)
            blocks.append(card)
        if not blocks:
            continue
        if not shadow:
            result = client.send_text('\n\n'.join(blocks))
            if summary:
                db.record_delivery('summary:' + day.isoformat(), None, {'summary'}, None, result, now)
            if not result.success:
                failed += 1
                break
        sent += 1
        for event in pending:
            key = event.row.rule.rule_id
            acknowledge(states[key], event)
            db.save_alert_state(mode, key, asdict(states[key]))
    if shadow:
        print(f'Shadow messages={sent}, decisions=' + str([
            (e.row.rule.origin, e.row.rule.destination, sorted(e.signal.reasons))
            for e in events]), flush=True)
    return sent, failed
