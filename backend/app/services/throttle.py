"""Failure counters for sign-in, kept in Redis so every worker shares them. If Redis is down they stand aside."""
import hashlib
import logging

import redis

from app.core.config import settings

log = logging.getLogger("docuflow.throttle")
WINDOW_SECONDS = 15 * 60


def _client() -> redis.Redis:
    return redis.Redis.from_url(settings.redis_url, socket_timeout=1)


def _key(scope: str, who: str) -> str:
    # Only a hash of the address is stored.
    return f"throttle:{scope}:{hashlib.sha256(who.lower().encode()).hexdigest()[:32]}"


def blocked(scope: str, who: str, limit: int) -> bool:
    try:
        return int(_client().get(_key(scope, who)) or 0) >= limit
    except Exception:
        log.warning("throttle unavailable; not limiting")
        return False


def record_failure(scope: str, who: str) -> None:
    try:
        client, key = _client(), _key(scope, who)
        if client.incr(key) == 1:
            client.expire(key, WINDOW_SECONDS)
    except Exception:
        log.warning("throttle unavailable; failure not counted")


def take(scope: str, who: str, limit: int, window: int) -> bool:
    """Count one use of something that costs money; False once `limit` uses fall inside the window."""
    try:
        client, key = _client(), _key(scope, who)
        used = client.incr(key)
        if used == 1:
            client.expire(key, window)
        return used <= limit
    except Exception:
        log.warning("throttle unavailable; not limiting")
        return True


def clear(scope: str, who: str) -> None:
    try:
        _client().delete(_key(scope, who))
    except Exception:
        pass


def reset() -> None:
    """Forget every counter. For tests."""
    client = _client()
    for key in client.scan_iter("throttle:*"):
        client.delete(key)
