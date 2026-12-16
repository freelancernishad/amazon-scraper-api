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
    conn.execute(
        "CREATE TABLE IF NOT EXISTS request_logs ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "created_at REAL NOT NULL, "
        "time_str TEXT NOT NULL, "
        "method TEXT NOT NULL, "
        "path TEXT NOT NULL, "
        "query_string TEXT, "
        "full_url TEXT, "
        "status INTEGER NOT NULL, "
        "cache_state TEXT, "
        "served_by TEXT, "
        "latency_ms INTEGER NOT NULL, "
        "client_ip TEXT, "
        "request_headers TEXT, "
        "query_params TEXT, "
        "response_headers TEXT, "
        "response_body TEXT, "
        "response_size INTEGER DEFAULT 0)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_req_logs_id ON request_logs(id DESC)")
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


_LOG_MAX_ROWS = int(os.environ.get("REQUEST_LOG_MAX_ROWS", "2000"))
_LOG_MAX_BODY = 65_536
_log_writes = 0


def log_request(
    method, path, query_string, full_url, status, cache_state, served_by,
    latency_ms, client_ip="", request_headers=None, query_params=None,
    response_headers=None, response_body="",
):
    """Persist an API request/response record in SQLite and return its row id."""
    global _log_writes
    now = time.time()
    time_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    body_str = response_body if isinstance(response_body, str) else ""
    body_size = len(body_str.encode("utf-8", "ignore"))
    if len(body_str) > _LOG_MAX_BODY:
        body_str = body_str[:_LOG_MAX_BODY] + "\n... [truncated]"
    try:
        with _lock:
            db = _db()
            cur = db.execute(
                "INSERT INTO request_logs ("
                "created_at, time_str, method, path, query_string, full_url, "
                "status, cache_state, served_by, latency_ms, client_ip, "
                "request_headers, query_params, response_headers, response_body, response_size"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    now,
                    time_str,
                    str(method or "GET"),
                    str(path or ""),
                    str(query_string or ""),
                    str(full_url or ""),
                    int(status),
                    str(cache_state or ""),
                    str(served_by or ""),
                    int(round(latency_ms or 0)),
                    str(client_ip or ""),
                    json.dumps(request_headers or {}, ensure_ascii=False),
                    json.dumps(query_params or {}, ensure_ascii=False),
                    json.dumps(response_headers or {}, ensure_ascii=False),
                    body_str,
                    body_size,
                ),
            )
            row_id = cur.lastrowid
            _log_writes += 1
            if _log_writes % 50 == 0 and _LOG_MAX_ROWS > 0:
                db.execute(
                    "DELETE FROM request_logs WHERE id NOT IN ("
                    "SELECT id FROM request_logs ORDER BY id DESC LIMIT ?)",
                    (_LOG_MAX_ROWS,),
                )
            db.commit()
            return row_id
    except Exception:
        return None


def list_request_logs(page=1, per_page=25, q=None, status_filter=None, cache_filter=None):
    """Return paginated summary rows from request_logs (newest first)."""
    page = max(1, int(page or 1))
    per_page = max(5, min(100, int(per_page or 25)))
    where = []
    params = []
    if q:
        like = f"%{q.strip()}%"
        where.append("(path LIKE ? OR query_string LIKE ? OR served_by LIKE ? OR client_ip LIKE ?)")
        params.extend([like, like, like, like])
    if status_filter == "ok":
        where.append("status >= 200 AND status < 400")
    elif status_filter == "err":
        where.append("status >= 400")
    elif status_filter and str(status_filter).isdigit():
        where.append("status = ?")
        params.append(int(status_filter))
    if cache_filter in ("HIT", "MISS"):
        where.append("cache_state = ?")
        params.append(cache_filter)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    offset = (page - 1) * per_page
    try:
        with _lock:
            db = _db()
            total = int(db.execute(f"SELECT COUNT(*) FROM request_logs {where_sql}", params).fetchone()[0])
            rows = db.execute(
                f"SELECT id, time_str, method, path, query_string, status, cache_state, "
                f"served_by, latency_ms, client_ip, response_size "
                f"FROM request_logs {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
                params + [per_page, offset],
            ).fetchall()
        items = [
            {
                "id": r[0],
                "time": r[1],
                "method": r[2],
                "path": r[3],
                "query_string": r[4] or "",
                "status": r[5],
                "cache": r[6] or "",
                "served_by": r[7] or "",
                "latency_ms": r[8],
                "client_ip": r[9] or "",
                "response_size": r[10] or 0,
            }
            for r in rows
        ]
        total_pages = max(1, (total + per_page - 1) // per_page)
        return {
            "items": items,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
        }
    except Exception:
        return {"items": [], "total": 0, "page": page, "per_page": per_page, "total_pages": 1}


def get_request_log(log_id):
    """Return full details (headers, query params, response body) for a single log id."""
    try:
        with _lock:
            row = _db().execute(
                "SELECT id, time_str, method, path, query_string, full_url, status, "
                "cache_state, served_by, latency_ms, client_ip, request_headers, "
                "query_params, response_headers, response_body, response_size "
                "FROM request_logs WHERE id = ?",
                (int(log_id),),
            ).fetchone()
        if not row:
            return None

        def _j(s):
            try:
                return json.loads(s) if s else {}
            except Exception:
                return {}

        return {
            "id": row[0],
            "time": row[1],
            "method": row[2],
            "path": row[3],
            "query_string": row[4] or "",
            "full_url": row[5] or "",
            "status": row[6],
            "cache": row[7] or "",
            "served_by": row[8] or "",
            "latency_ms": row[9],
            "client_ip": row[10] or "",
            "request_headers": _j(row[11]),
            "query_params": _j(row[12]),
            "response_headers": _j(row[13]),
            "response_body": row[14] or "",
            "response_size": row[15] or 0,
        }
    except Exception:
        return None


def clear_request_logs():
    try:
        with _lock:
            db = _db()
            db.execute("DELETE FROM request_logs")
            db.commit()
    except Exception:
        pass
