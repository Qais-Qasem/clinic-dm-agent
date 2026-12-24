"""Checks that run before a webhook request reaches the agent."""
import hashlib
import hmac
import time
from collections import OrderedDict, deque


def valid_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """Meta signs every POST body with the app secret (X-Hub-Signature-256)."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[len("sha256="):].encode())


def valid_verify_token(expected: str, received: str | None) -> bool:
    if not expected or received is None:
        return False
    return hmac.compare_digest(expected.encode(), received.encode())


def mask_id(sender_id: str) -> str:
    """Stable short tag for logs, so phone numbers and user ids never appear in them."""
    return hashlib.sha256(sender_id.encode()).hexdigest()[:8]


class SeenMessages:
    """Meta retries deliveries, so remember recent message ids (in memory)."""

    def __init__(self, size: int = 5000):
        self.size = size
        self._ids: OrderedDict[str, None] = OrderedDict()

    def is_duplicate(self, message_id: str) -> bool:
        if not message_id:
            return False
        if message_id in self._ids:
            return True
        self._ids[message_id] = None
        while len(self._ids) > self.size:
            self._ids.popitem(last=False)
        return False


class RateLimiter:
    """Sliding one minute window per sender (in memory, single process)."""

    def __init__(self, max_senders: int = 10_000):
        self.max_senders = max_senders
        self._hits: OrderedDict[str, deque] = OrderedDict()

    def allow(self, sender_id: str, limit: int) -> bool:
        now = time.monotonic()
        hits = self._hits.setdefault(sender_id, deque())
        self._hits.move_to_end(sender_id)
        while len(self._hits) > self.max_senders:
            self._hits.popitem(last=False)
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True
