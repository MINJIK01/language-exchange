"""Sending web pushes: a small interface, the pywebpush implementation, and the fan-out."""

import logging
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

# The whole fan-out waits this long at most; slower pushes are left behind.
SEND_TIMEOUT = 3.0
DEFAULT_TTL = 86400


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: str
    auth: str


class Sender(Protocol):
    def send(self, subscription: Subscription, payload: str, ttl: int = DEFAULT_TTL) -> int:
        """Send one push and return the push service's HTTP status. May raise.

        ttl is how many seconds the push service keeps it while the device is unreachable.
        """
        ...


class _NoRedirectSession(requests.Session):
    def request(self, method, url, **kwargs):  # type: ignore[override]
        kwargs["allow_redirects"] = False
        return super().request(method, url, **kwargs)


class PywebpushSender:
    def __init__(self, private_key: str, subject: str, timeout: float = SEND_TIMEOUT) -> None:
        self._private_key = private_key
        self._subject = subject
        self._timeout = timeout

    def send(self, subscription: Subscription, payload: str, ttl: int = DEFAULT_TTL) -> int:
        from py_vapid import Vapid
        from pywebpush import WebPushException, webpush

        info = {
            "endpoint": subscription.endpoint,
            "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
        }
        try:
            with _NoRedirectSession() as session:
                response = webpush(
                    info,
                    data=payload,
                    vapid_private_key=Vapid.from_string(self._private_key),
                    vapid_claims={"sub": self._subject},
                    ttl=ttl,
                    headers={"Urgency": "high"},
                    timeout=self._timeout,
                    requests_session=session,
                )
        except WebPushException as exc:
            # The message may contain the endpoint, so only the status is passed on.
            status = getattr(exc.response, "status_code", None)
            if isinstance(status, int):
                return status
            raise RuntimeError("web push failed") from None
        return int(getattr(response, "status_code", 201))


def host_of(endpoint: str) -> str:
    return urlsplit(endpoint).hostname or "?"


def send_all(
    sender: Sender,
    targets: list[tuple[int, Subscription]],
    payload: str | Mapping[int, str],
    timeout: float | None = None,
    ttl: int = DEFAULT_TTL,
) -> dict[int, int | None]:
    """Send to every target at once and return {id: status}; None for a failure or a late one.

    The payload is one text for everyone, or a text for each target id. Never raises, and
    never waits longer than the timeout in total.
    """
    if not targets:
        return {}
    limit = SEND_TIMEOUT if timeout is None else timeout
    executor = ThreadPoolExecutor(max_workers=len(targets))
    try:
        futures = {
            executor.submit(
                sender.send, sub, payload if isinstance(payload, str) else payload[key], ttl
            ): (key, sub)
            for key, sub in targets
        }
        done, _ = wait(futures, timeout=limit)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    results: dict[int, int | None] = {}
    for future, (key, sub) in futures.items():
        status: int | None = None
        if future not in done:
            logger.warning("Push to %s timed out", host_of(sub.endpoint))
        else:
            try:
                status = int(future.result())
            except Exception as exc:
                # Not the exception text: it can hold the endpoint.
                logger.warning("Push to %s failed: %s", host_of(sub.endpoint), type(exc).__name__)
        results[key] = status
    return results
