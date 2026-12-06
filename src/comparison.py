"""Comparable daily-price groups shared by storage and the detector."""
from datetime import date

from src.models import ComparisonKey, Offer


def comparison_key(offer: Offer, observation_day: date) -> ComparisonKey | None:
    lead = (offer.departure_date - observation_day).days
    if lead < 0 or offer.stops is None or offer.currency != 'rub':
        return None
    lead_bucket = next((i for i, upper in enumerate((7, 14, 29, 59, 89)) if lead <= upper), 5)
    duration_bucket = None
    if offer.trip_type == 'round_trip':
        if offer.return_date is None or offer.return_stops is None:
            return None
        nights = (offer.return_date - offer.departure_date).days
        if nights < 1:
            return None
        duration_bucket = next((i for i, upper in enumerate((3, 7, 14)) if nights <= upper), 3)
    return ComparisonKey(offer.origin, offer.destination, offer.trip_type, offer.currency,
                         offer.stops, offer.return_stops if offer.trip_type == 'round_trip' else None,
                         lead_bucket, duration_bucket)
