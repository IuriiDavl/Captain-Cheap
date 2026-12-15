"""Plan one batch per collection. Commit positive transitions only after delivery."""
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from datetime import date

from src.board import RouteView, earlier_option
from src.config import local_today
from src.models import AppConfig, Signal, Offer
from src.telegram import format_alert, is_sendable, linked_parts

HOT = {'special', 'discount', 'historical_low'}


@dataclass
class AlertState:
    within: bool | None = None
    direct: bool | None = None
    baseline: str | None = None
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
    groups = {}
    for row in rows:
        key = row.rule.rule_id
        state = states[key] = AlertState(**db.alert_state(mode, key))
        for event in decide(row, signals, state, config):
            groups.setdefault(event.signal.offer.key, []).append(event)
        db.save_alert_state(mode, key, asdict(state))

    batches = []
    text, pending = digest, []
    for group in groups.values():
        event = group[0]
        reasons = set.union(*(e.signal.reasons for e in group))
        card = format_alert(event.row, replace(event.signal, reasons=reasons), config.timezone)
        if text and len(linked_parts(text + '\n\n' + card)) > 1:
            batches.append((text, pending))
            text, pending = '', []
        text = (text + '\n\n' + card).strip()
        pending.extend(group)
    if text:
        batches.append((text, pending))

    sent = failed = 0
    for index, (text, pending) in enumerate(batches):
        now = clock()
        if any(not is_sendable(e.signal.offer, now) for e in pending):
            continue
        if shadow:
            continue_delivery = True
        else:
            result = client.send_text(text)
            if digest and index == 0:
                db.record_delivery('summary:' + local_today(now, config.timezone).isoformat(),
                                   None, {'summary'}, None, result, now)
            continue_delivery = result.success
        if not continue_delivery:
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
            for group in groups.values() for e in group]), flush=True)
    return sent, failed
