"""Multi-node Worker Pool with Round-Robin Load Balancing & Auto-Failover.

Allows a central cPanel/server instance to act as Master Router + shared cache
in front of one or more Worker Nodes (e.g., laptops/PCs exposed via Cloudflare
Tunnel, or other VPS servers).

Environment variables (all optional):
    WORKER_NODES            comma-separated worker base URLs, e.g.
                            https://node1.example.com,https://node2.example.com
    WORKER_FALLBACK_LOCAL   "true" (default) to fall back to local scraping if
                            all workers are offline/blocked; "false" to return 502
    WORKER_CONNECT_TIMEOUT  seconds to wait for worker connection (default: 5)
    WORKER_READ_TIMEOUT     seconds to wait for worker response (default: 45)
    WORKER_COOLDOWN_SECONDS seconds to skip a failed/blocked worker (default: 120)
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request


ROUTER_HOP_HEADER = "X-Router-Hop"
_BLOCK_MARKERS = ("503 dogs", "captcha", "bot-check", "blocked", "checkpoint", "waf")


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
CONNECT_TIMEOUT = float(os.environ.get("WORKER_CONNECT_TIMEOUT", "5"))
READ_TIMEOUT = float(os.environ.get("WORKER_READ_TIMEOUT", "45"))
COOLDOWN_SECONDS = float(os.environ.get("WORKER_COOLDOWN_SECONDS", "120"))

_lock = threading.Lock()
_rr_index = 0
_cooldown_until = {}   # node_url -> monotonic timestamp
_stats = {}            # node_url -> {"ok": int, "fail": int, "last_error": str|None}


def enabled():
    return bool(NODES)


def _node_stats(url):
    return _stats.setdefault(url, {"ok": 0, "fail": 0, "last_error": None})


def _mark_ok(url):
    with _lock:
        _cooldown_until.pop(url, None)
        st = _node_stats(url)
        st["ok"] += 1
        st["last_error"] = None


def _mark_fail(url, reason):
    with _lock:
        _cooldown_until[url] = time.monotonic() + COOLDOWN_SECONDS
        st = _node_stats(url)
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]


def _ordered_candidates():
    """Return healthy nodes in round-robin order, followed by cooled-down nodes
    (soonest-expiring first) as a last resort before local fallback."""
    global _rr_index
    now = time.monotonic()
    with _lock:
        if not NODES:
            return []
        start = _rr_index % len(NODES)
        _rr_index += 1
        rotated = NODES[start:] + NODES[:start]
        healthy = [u for u in rotated if _cooldown_until.get(u, 0.0) <= now]
        cooling = sorted(
            [u for u in rotated if _cooldown_until.get(u, 0.0) > now],
            key=lambda u: _cooldown_until[u],
        )
        return healthy + cooling


def _looks_all_blocked(status, body_text):
    """Detect HTTP 200 bulk/price-stock responses where every item failed with an
    Amazon block (e.g. 503 dogs page), so we can failover to another worker."""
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
    """Try forwarding GET `path?query_string` to healthy worker nodes.

    Returns (status_code, body_text, served_by_url) on success (including 400/404
    client errors from a healthy worker), or None if all workers failed/blocked.
    """
    candidates = _ordered_candidates()
    if not candidates:
        return None

    qs = f"?{query_string}" if query_string else ""
    for base in candidates:
        url = f"{base}{path}{qs}"
        req = urllib.request.Request(
            url,
            method="GET",
            headers={
                ROUTER_HOP_HEADER: "1",
                "Accept": "application/json",
                "User-Agent": "AmazonScraper-Router/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=READ_TIMEOUT) as resp:
                status = resp.status
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            status = e.code
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            # 400/404 are valid application responses (bad param / ASIN not found)
            if status in (400, 404):
                _mark_ok(base)
                return status, body, base
            # 502/503/504/530 (Cloudflare Tunnel down, Amazon blocked) -> failover
            _mark_fail(base, f"HTTP {status}")
            continue
        except Exception as e:
            _mark_fail(base, f"{type(e).__name__}: {e}")
            continue

        if _looks_all_blocked(status, body):
            _mark_fail(base, "Amazon block in bulk response")
            continue

        _mark_ok(base)
        return status, body, base

    return None


def status():
    """Health/status summary of all configured worker nodes for GET /health."""
    now = time.monotonic()
    with _lock:
        out = []
        for url in NODES:
            cd = max(0.0, _cooldown_until.get(url, 0.0) - now)
            st = _node_stats(url)
            out.append({
                "url": url,
                "state": "cooldown" if cd > 0 else "healthy",
                "cooldown_remaining_s": round(cd, 1),
                "ok": st["ok"],
                "fail": st["fail"],
                "last_error": st["last_error"],
            })
        return {
            "enabled": bool(NODES),
            "fallback_local": FALLBACK_LOCAL,
            "nodes": out,
        }
