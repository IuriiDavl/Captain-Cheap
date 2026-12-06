"""Small bounded HTTP boundary; never return exception text or response error bodies."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests


@dataclass
class HttpResult:
    payload: dict | None
    error: str | None


class SafeHTTP:
    def __init__(self, session, *, max_requests=400, max_seconds=420, interval=.25, sleep=time.sleep):
        self.session = session
        self.max_requests = max_requests
        self.deadline = time.monotonic() + max_seconds
        self.interval = interval
        self.sleep = sleep
        self.requests_count = 0
        self.auth_failed = False
        self.rate_limited_until = 0.0

    @property
    def can_request(self) -> bool:
        return (not self.auth_failed and self.requests_count < self.max_requests
                and time.monotonic() >= self.rate_limited_until
                and time.monotonic() + self.interval < self.deadline)

    def request(self, method: str, url: str, **kwargs) -> HttpResult:
        error = 'network_error'
        for attempt in range(3):
            if self.auth_failed:
                return HttpResult(None, 'auth_error')
            if time.monotonic() < self.rate_limited_until:
                return HttpResult(None, 'rate_limited')
            if self.requests_count >= self.max_requests or time.monotonic() + self.interval >= self.deadline:
                return HttpResult(None, 'request_budget_exhausted')
            self.sleep(self.interval)
            self.requests_count += 1
            wait = 2 ** attempt + random.uniform(0, .25)
            try:
                remaining = max(.1, self.deadline - time.monotonic())
                response = self.session.request(method, url, timeout=(min(5, remaining), min(20, remaining)),
                                                allow_redirects=False, **kwargs)
            except requests.RequestException:
                error = 'network_error'
            else:
                if response.status_code in (401, 403):
                    self.auth_failed = True
                    return HttpResult(None, 'auth_error')
                if response.status_code == 429:
                    error = 'rate_limited'
                    text = response.headers.get('Retry-After')
                    if not text:
                        try:
                            payload = response.json()
                            text = str(payload.get('parameters', {}).get('retry_after', ''))
                        except (ValueError, AttributeError, TypeError):
                            text = None
                    if text:
                        try:
                            wait = max(0, float(text))
                        except ValueError:
                            try:
                                wait = max(0, (parsedate_to_datetime(text) - datetime.now(timezone.utc)).total_seconds())
                            except (ValueError, TypeError, OverflowError):
                                return HttpResult(None, error)
                elif response.status_code >= 500:
                    error = 'server_error'
                elif response.status_code != 200:
                    return HttpResult(None, f'http_{response.status_code}')
                else:
                    try:
                        payload = response.json()
                    except ValueError:
                        return HttpResult(None, 'invalid_json')
                    if not isinstance(payload, dict):
                        return HttpResult(None, 'invalid_schema')
                    return HttpResult(payload, None)
            if attempt == 2 or wait > 30 or time.monotonic() + wait >= self.deadline:
                if error == 'rate_limited':
                    self.rate_limited_until = time.monotonic() + wait
                break
            self.sleep(wait)
        return HttpResult(None, error)
