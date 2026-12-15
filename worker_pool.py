"""Multi-node Worker Pool with Active Health Checks, Round-Robin & Auto-Failover.

Allows a central cPanel/server instance to act as Master Router + shared cache
in front of one or more Worker Nodes (e.g., laptops/PCs exposed via Cloudflare
Tunnel, or other VPS servers).

Node states:
    "healthy"   online (/health 200) and not in block cooldown
    "cooldown"  online, but recently blocked by Amazon (skipped until cooldown ends)
    "offline"   unreachable / PC turned off / tunnel 530 (skipped completely until back online)

Environment variables (all optional):
    WORKER_NODES            comma-separated worker base URLs, e.g.
                            https://node1.example.com,https://node2.example.com
    WORKER_FALLBACK_LOCAL   "true" (default) to fall back to local scraping if
                            all workers are offline/blocked; "false" to return 502
    WORKER_READ_TIMEOUT     seconds to wait for worker scrape response (default: 45)
    LOCAL_COOLDOWN_SECONDS  seconds to cool down blocked cPanel/local IP (default: 1800 = 30 min)
    WORKER_COOLDOWN_SECONDS seconds to cool down a blocked worker PC/node (default: 300 = 5 min)
    WORKER_HEALTH_INTERVAL  seconds between background /health probes (default: 30)
    WORKER_HEALTH_TIMEOUT   seconds to wait for each /health probe (default: 3)
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import time

import config
from curl_cffi import requests as curl_requests


ROUTER_HOP_HEADER = "X-Router-Hop"
_BLOCK_MARKERS = ("503 dogs", "captcha", "bot-check", "blocked", "checkpoint", "waf")
# Cloudflare Tunnel / origin-down HTTP codes -> treat node as offline immediately
_OFFLINE_HTTP_CODES = (521, 522, 523, 524, 530)

_tls = threading.local()


def _http_session():
    """Thread-local persistent HTTP/2 Keep-Alive session for reusing TCP+TLS
    connections to Cloudflare Tunnel worker nodes."""
    sess = getattr(_tls, "session", None)
    if sess is None:
        sess = curl_requests.Session()
        _tls.session = sess
    return sess


def _parse_nodes():
    raw = os.environ.get("WORKER_NODES") or ""
    nodes = []
    for part in raw.split(","):
        url = part.strip().rstrip("/")
        if url and url.startswith(("http://", "https://")) and url not in nodes:
            nodes.append(url)
    return nodes


NODES = _parse_nodes()
FALLBACK_LOCAL = os.environ.get("WORKER_FALLBACK_LOCAL", "true").strip().lower() not in ("0", "false", "no", "off")
READ_TIMEOUT = float(os.environ.get("WORKER_READ_TIMEOUT", "45"))
LOCAL_COOLDOWN_SECONDS = float(os.environ.get("LOCAL_COOLDOWN_SECONDS", "1800"))
WORKER_COOLDOWN_SECONDS = float(os.environ.get("WORKER_COOLDOWN_SECONDS", "300"))
HEALTH_INTERVAL = float(os.environ.get("WORKER_HEALTH_INTERVAL", "30"))
HEALTH_TIMEOUT = float(os.environ.get("WORKER_HEALTH_TIMEOUT", "3"))

_lock = threading.Lock()
_probe_lock = threading.Lock()
_rr_index = 0
_cooldown_until = {}   # node_url -> monotonic timestamp (Amazon block cooldown)
_online = {}           # node_url -> bool (None/missing = not yet probed)
_last_probe = 0.0      # monotonic timestamp of last full probe_all()
_probe_started = False
_stats = {}            # node_url -> {"ok": int, "fail": int, "last_error": str|None, "latency_ms": int|None}
_local_cooldown_until = 0.0
_local_stats = {"ok": 0, "fail": 0, "last_error": None}


def enabled():
    return bool(NODES)


def local_is_healthy():
    """True when this local server (cPanel) is NOT in 30-min block cooldown."""
    with _lock:
        return time.monotonic() >= _local_cooldown_until


def mark_local_ok():
    with _lock:
        _local_stats["ok"] += 1
        _local_stats["last_error"] = None


def mark_local_blocked(reason):
    """Put this local server (cPanel) into LOCAL_COOLDOWN_SECONDS (default 30 min)
    so subsequent requests go straight to healthy worker nodes without hitting cPanel."""
    global _local_cooldown_until
    with _lock:
        _local_cooldown_until = time.monotonic() + LOCAL_COOLDOWN_SECONDS
        _local_stats["fail"] += 1
        _local_stats["last_error"] = str(reason)[:200]


def _node_stats(url):
    return _stats.setdefault(url, {"ok": 0, "fail": 0, "last_error": None, "latency_ms": None})


def _mark_ok(url):
    with _lock:
        _online[url] = True
        _cooldown_until.pop(url, None)
        st = _node_stats(url)
        st["ok"] += 1
        st["last_error"] = None


def _mark_offline(url, reason):
    with _lock:
        _online[url] = False
        st = _node_stats(url)
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]


def _mark_blocked(url, reason):
    with _lock:
        _online[url] = True
        _cooldown_until[url] = time.monotonic() + WORKER_COOLDOWN_SECONDS
        st = _node_stats(url)
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]


def _probe_one(url):
    """Fast GET <url>/health over Keep-Alive session to check if worker PC/tunnel is online."""
    t0 = time.perf_counter()
    try:
        resp = _http_session().get(
            f"{url}/health",
            headers={ROUTER_HOP_HEADER: "1", "User-Agent": "AmazonScraper-HealthProbe/1.0"},
            timeout=HEALTH_TIMEOUT,
        )
        ok = resp.status_code == 200
        err = None if ok else f"HTTP {resp.status_code}"
    except Exception as e:
        ok = False
        err = f"{type(e).__name__}: {e}"
    ms = round((time.perf_counter() - t0) * 1000)
    with _lock:
        _online[url] = ok
        st = _node_stats(url)
        st["latency_ms"] = ms if ok else None
        if not ok:
            st["last_error"] = str(err)[:200]
        elif st["last_error"] and "HTTP" in st["last_error"] or (st["last_error"] and "Error" in st["last_error"]):
            # Clear stale offline error once the PC comes back online
            if _cooldown_until.get(url, 0.0) <= time.monotonic():
                st["last_error"] = None
    return ok


def probe_all(force=False):
    """Probe all worker nodes in parallel (throttled to at most once every 5s unless force=True)."""
    global _last_probe
    if not NODES:
        return
    with _probe_lock:
        now = time.monotonic()
        if not force and _last_probe > 0.0 and (now - _last_probe) < 5.0:
            return
        with ThreadPoolExecutor(max_workers=min(10, len(NODES))) as pool:
            list(pool.map(_probe_one, NODES))
        _last_probe = time.monotonic()


def _ensure_background_probe():
    global _probe_started
    if not NODES:
        return
    with _lock:
        if _probe_started:
            return
        _probe_started = True

    def _loop():
        while True:
            try:
                probe_all(force=True)
            except Exception:
                pass
            time.sleep(max(5.0, HEALTH_INTERVAL))

    threading.Thread(target=_loop, name="worker-health-probe", daemon=True).start()


def _ordered_candidates():
    """Return ONLY online nodes: healthy first (round-robin), then online nodes
    in block-cooldown (soonest-expiring first). Offline nodes are skipped."""
    global _rr_index
    if not NODES:
        return []
    _ensure_background_probe()
    # If we have never probed yet (cold start), probe once quickly in parallel
    with _lock:
        never_probed = _last_probe == 0.0
    if never_probed:
        probe_all(force=True)

    now = time.monotonic()
    with _lock:
        start = _rr_index % len(NODES)
        _rr_index += 1
        rotated = NODES[start:] + NODES[:start]
        online_nodes = [u for u in rotated if _online.get(u, True) is True]
        # Skip both offline nodes AND nodes currently in 30-min block cooldown
        return [u for u in online_nodes if _cooldown_until.get(u, 0.0) <= now]


def looks_all_blocked(status, body_text):
    """Detect HTTP 200 bulk/price-stock responses where every item failed with an
    Amazon block (e.g. 503 dogs page), so we can trigger cooldown & failover."""
    if status != 200 or not body_text:
        return False
    try:
        data = json.loads(body_text)
    except Exception:
        return False
    rows = data.get("products")
    if not isinstance(rows, list) or not rows:
        return False
    errors = [str(r.get("error") or "").lower() for r in rows if isinstance(r, dict)]
    if len(errors) != len(rows) or any(not e for e in errors):
        return False
    return any(any(m in e for m in _BLOCK_MARKERS) for e in errors)


def forward(path, query_string):
    """Try forwarding GET `path?query_string` to online worker nodes only.

    Offline nodes are skipped immediately. Returns (status, body, served_by)
    on success (including 400/404), or None if no online worker succeeded.
    """
    candidates = _ordered_candidates()
    if not candidates:
        return None

    qs = f"?{query_string}" if query_string else ""
    sess = _http_session()
    for base in candidates:
        url = f"{base}{path}{qs}"
        try:
            resp = sess.get(
                url,
                headers={
                    ROUTER_HOP_HEADER: "1",
                    "Accept": "application/json",
                    "User-Agent": "AmazonScraper-Router/1.0",
                },
                timeout=READ_TIMEOUT,
            )
            status = resp.status_code
            body = resp.text or ""
        except Exception as e:
            _mark_offline(base, f"{type(e).__name__}: {e}")
            continue

        if status in (400, 404):
            _mark_ok(base)
            return status, body, base
        if status in _OFFLINE_HTTP_CODES:
            _mark_offline(base, f"HTTP {status} (offline/tunnel down)")
            continue
        if status >= 500:
            _mark_blocked(base, f"HTTP {status}")
            continue

        if looks_all_blocked(status, body):
            _mark_blocked(base, "Amazon block in bulk response")
            continue

        _mark_ok(base)
        return status, body, base

    return None


def _proxy_label(url, idx):
    """Mask credentials so /health never exposes proxy usernames or passwords."""
    host = url.split("://", 1)[-1]
    if "@" in host:
        host = host.split("@", 1)[1]
    host = host.split("/", 1)[0]
    return f"Proxy #{idx + 1} ({host})"


def status(refresh=True):
    """Live health/status summary of all configured worker nodes for GET /health."""
    if NODES:
        if refresh:
            probe_all(force=False)
        _ensure_background_probe()
    now = time.monotonic()
    with _lock:
        out = []
        for url in NODES:
            is_up = _online.get(url, False)
            cd = max(0.0, _cooldown_until.get(url, 0.0) - now)
            if not is_up:
                state = "offline"
            elif cd > 0:
                state = "cooldown"
            else:
                state = "healthy"
            st = _node_stats(url)
            out.append({
                "url": url,
                "state": state,
                "online": bool(is_up),
                "latency_ms": st["latency_ms"],
                "cooldown_remaining_s": round(cd, 1),
                "ok": st["ok"],
                "fail": st["fail"],
                "last_error": st["last_error"],
            })
        local_cd = max(0.0, _local_cooldown_until - now)
        local_info = {
            "state": "cooldown" if local_cd > 0 else "healthy",
            "cooldown_remaining_s": round(local_cd, 1),
            "proxy_configured": bool(config.AMAZON_PROXY),
            "proxy_count": len(config.AMAZON_PROXIES),
            "ok": _local_stats["ok"],
            "fail": _local_stats["fail"],
            "last_error": _local_stats["last_error"],
        }
        proxies_info = [
            {"id": f"proxy:{i}", "label": _proxy_label(p, i)}
            for i, p in enumerate(config.AMAZON_PROXIES)
        ]
        return {
            "enabled": bool(NODES),
            "strategy": "local-first-then-workers",
            "local_cooldown_seconds": int(LOCAL_COOLDOWN_SECONDS),
            "worker_cooldown_seconds": int(WORKER_COOLDOWN_SECONDS),
            "local": local_info,
            "proxies": proxies_info,
            "online_count": sum(1 for n in out if n["online"]),
            "total_count": len(out),
            "nodes": out,
        }
