"""Lightweight thread-safe SQLite TTL cache + DontCache marker.

Caches successful JSON API responses on disk (cache.db) so repeat requests
return in milliseconds and protect the server IP from Amazon rate limits.

Environment variables (all optional):
    CACHE_ENABLED       "1"/"true" (default) or "0"/"false" to disable
    CACHE_DB_PATH       SQLite file path (default: <app_dir>/cache.db)
    CACHE_DEFAULT_TTL   default TTL in seconds for price/product routes (default: 1800 = 30 min)
"""
import json
import os
import sqlite3
import threading
import time


class DontCache:
    """Wrap a result to return it without storing it."""

    def __init__(self, data):
        self.data = data


_APP_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")
CACHE_DB_PATH = os.environ.get("CACHE_DB_PATH") or os.path.join(_APP_DIR, "cache.db")
DEFAULT_TTL = int(os.environ.get("CACHE_DEFAULT_TTL", "1800"))

# Per-route TTL in seconds (overridable via CACHE_DEFAULT_TTL for price routes)
ROUTE_TTLS = {
    "/products/full": DEFAULT_TTL,
    "/products/price-stock": DEFAULT_TTL,
    "/products/details": DEFAULT_TTL,
    "/products/bulk": DEFAULT_TTL,
    "/products/offers": DEFAULT_TTL,
    "/products/lookup": DEFAULT_TTL,
    "/products/search-by-image": DEFAULT_TTL,
    "/scrape": DEFAULT_TTL,
    "/search": DEFAULT_TTL,
    "/deals": DEFAULT_TTL,
    "/best-sellers": DEFAULT_TTL,
    "/categories/products": DEFAULT_TTL,
    "/sellers/products": DEFAULT_TTL,
    "/products/variations": 3 * 3600,
    "/products/reviews": 3 * 3600,
    "/sellers/feedback": 6 * 3600,
    "/influencers/posts": 6 * 3600,
    "/influencers/posts/products": 3 * 3600,
    "/sellers/details": 12 * 3600,
    "/influencers/details": 12 * 3600,
    "/search/autocomplete": 12 * 3600,
    "/categories": 24 * 3600,
    "/categories/tree": 24 * 3600,
    "/best-sellers/categories": 24 * 3600,
}

_lock = threading.Lock()
_conn = None
_writes = 0
_hits = 0
_misses = 0
_local = threading.local()


def set_bypass(flag):
    """When True on this thread, cache.get() returns None (used by ?fresh=true)."""
    _local.bypass = bool(flag)


def is_bypassed():
    return bool(getattr(_local, "bypass", False))


def _db():
    global _conn
    if _conn is not None:
        return _conn
    conn = sqlite3.connect(CACHE_DB_PATH, check_same_thread=False, timeout=5.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS api_cache ("
        "key TEXT PRIMARY KEY, "
        "payload TEXT NOT NULL, "
        "expires_at REAL NOT NULL)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_api_cache_exp ON api_cache(expires_at)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS kv_state ("
        "key TEXT PRIMARY KEY, "
        "value TEXT NOT NULL, "
        "updated_at REAL NOT NULL)"
    )
    conn.commit()
    _conn = conn
    return _conn


def kv_get(key, default=None):
    """Read a JSON-serialized shared state object from SQLite (safe across Passenger workers)."""
    try:
        with _lock:
            row = _db().execute("SELECT value FROM kv_state WHERE key = ?", (key,)).fetchone()
            if row is None:
                return default
            return json.loads(row[0])
    except Exception:
        return default


def kv_set(key, obj):
    """Persist a JSON-serialized shared state object to SQLite (safe across Passenger workers)."""
    try:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        now = time.time()
        with _lock:
            db = _db()
            db.execute(
                "INSERT OR REPLACE INTO kv_state (key, value, updated_at) VALUES (?, ?, ?)",
                (key, raw, now),
            )
            db.commit()
    except Exception:
        pass


def make_key(path, params):
    """Canonical cache key from route path + validated params dict."""
    norm = path[7:] if path.startswith("/amazon/") else path
    return norm + ":" + json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def ttl_for(path):
    norm = path[7:] if path.startswith("/amazon/") else path
    return ROUTE_TTLS.get(norm, DEFAULT_TTL)


def get(key):
    """Return cached raw JSON string if present and unexpired, else None."""
    global _hits, _misses
    if not CACHE_ENABLED or is_bypassed():
        return None
    now = time.time()
    try:
        with _lock:
            row = _db().execute(
                "SELECT payload, expires_at FROM api_cache WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                _misses += 1
                return None
            payload, expires_at = row
            if expires_at <= now:
                _db().execute("DELETE FROM api_cache WHERE key = ?", (key,))
                _db().commit()
                _misses += 1
                return None
            _hits += 1
            return payload
    except Exception:
        return None


def stats():
    """Return lightweight cache hit/miss and stored entry count for the dashboard."""
    now = time.time()
    entries = 0
    if CACHE_ENABLED:
        try:
            with _lock:
                row = _db().execute(
                    "SELECT COUNT(*) FROM api_cache WHERE expires_at > ?", (now,)
                ).fetchone()
                entries = int(row[0]) if row else 0
        except Exception:
            entries = 0
    total = _hits + _misses
    return {
        "enabled": CACHE_ENABLED,
        "entries": entries,
        "hits": _hits,
        "misses": _misses,
        "hit_rate_percent": round((_hits / total) * 100, 1) if total else 0.0,
    }


def set(key, payload_json, ttl):
    """Store raw JSON string for `ttl` seconds."""
    global _writes
    if not CACHE_ENABLED or not ttl or ttl <= 0:
        return
    now = time.time()
    try:
        with _lock:
            db = _db()
            db.execute(
                "INSERT OR REPLACE INTO api_cache (key, payload, expires_at) VALUES (?, ?, ?)",
                (key, payload_json, now + ttl),
            )
            _writes += 1
            if _writes % 100 == 0:
                db.execute("DELETE FROM api_cache WHERE expires_at <= ?", (now,))
            db.commit()
    except Exception:
        pass
