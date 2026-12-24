"""Fixed-window request limits kept in the database, so they hold across servers and restarts.
Keys are stored as keyed hashes: no address or phone number is kept in this table."""
import hashlib
import hmac
import time


class TooManyRequests(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Too many requests")
        self.retry_after = retry_after


def key_hash(secret: bytes, value: str) -> str:
    return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()


def hit(conn, secret: bytes, bucket: str, value: str, limit: int, window_seconds: int) -> None:
    """Counts one request; raises TooManyRequests once the limit for this window is passed. Commits at once so the
    count survives a request that fails afterwards."""
    now = int(time.time())
    start = now - now % window_seconds
    row = conn.execute(
        "insert into wg.public_rate_limit(bucket, key_hash, window_start, hits) values (%s, %s, to_timestamp(%s), 1)"
        " on conflict (bucket, key_hash, window_start) do update set hits = wg.public_rate_limit.hits + 1"
        " returning hits", (bucket, key_hash(secret, value), start)).fetchone()
    conn.commit()
    if row["hits"] > limit:
        raise TooManyRequests(start + window_seconds - now)
