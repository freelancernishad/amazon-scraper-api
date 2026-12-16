"""Multi-node Worker Pool with Active Amazon Health/Speed Probing & Fastest-First Routing.

Checks cPanel (local) and all configured Worker Nodes periodically (and on-demand
via GET /health/check-all for cPanel Cron) using a tiny ~40 KB Amazon AJAX call:
  - Active & unblocked -> marked "healthy" with measured `amazon_latency_ms`
  - Amazon blocked (503 dogs / captcha / 502) -> placed in cooldown (skipped!)
  - Unreachable / PC off (530 / timeout) -> marked "offline" (skipped!)

Routing always picks the FASTEST healthy server first (comparing cPanel local
and all online healthy worker nodes by `amazon_latency_ms`), so real requests
never waste time hitting down or blocked servers.

Environment variables (all optional):
    WORKER_NODES            comma-separated worker base URLs
    WORKER_READ_TIMEOUT     seconds to wait for worker scrape response (default: 45)
    LOCAL_COOLDOWN_SECONDS  seconds to cool down blocked cPanel/local IP (default: 1800 = 30 min)
    WORKER_COOLDOWN_SECONDS seconds to cool down blocked worker PC/node (default: 900 = 15 min)
    WORKER_HEALTH_INTERVAL  seconds between fast /health online pings (default: 30)
    WORKER_HEALTH_TIMEOUT   seconds to wait for each /health ping (default: 3)
    AMAZON_CHECK_INTERVAL   seconds between automatic live Amazon checks (default: 600 = 10 min)
    AMAZON_CHECK_ASIN       ASIN used for lightweight Amazon check (default: B07QSFHT27)
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import time

import cache
import config
from curl_cffi import requests as curl_requests


ROUTER_HOP_HEADER = "X-Router-Hop"
_BLOCK_MARKERS = ("503 dogs", "captcha", "bot-check", "blocked", "checkpoint", "waf")
_OFFLINE_HTTP_CODES = (521, 522, 523, 524, 530)

_tls = threading.local()


def _http_session():
    """Thread-local persistent HTTP/2 Keep-Alive session."""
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


_ENV_NODES = _parse_nodes()
_ENV_FALLBACK_LOCAL = os.environ.get("WORKER_FALLBACK_LOCAL", "true").strip().lower() not in ("0", "false", "no", "off")
_ENV_LOCAL_COOLDOWN = float(os.environ.get("LOCAL_COOLDOWN_SECONDS", "1800"))
_ENV_WORKER_COOLDOWN = float(os.environ.get("WORKER_COOLDOWN_SECONDS", "900"))
_ENV_HEALTH_TIMEOUT = float(os.environ.get("WORKER_HEALTH_TIMEOUT", "8"))
_ENV_AMAZON_CHECK_INTERVAL = float(os.environ.get("AMAZON_CHECK_INTERVAL", "600"))
_ENV_AMAZON_CHECK_ASIN = (os.environ.get("AMAZON_CHECK_ASIN") or "B07QSFHT27").strip().upper()

NODES = list(_ENV_NODES)
FALLBACK_LOCAL = _ENV_FALLBACK_LOCAL
READ_TIMEOUT = float(os.environ.get("WORKER_READ_TIMEOUT", "45"))
LOCAL_COOLDOWN_SECONDS = _ENV_LOCAL_COOLDOWN
WORKER_COOLDOWN_SECONDS = _ENV_WORKER_COOLDOWN
HEALTH_INTERVAL = float(os.environ.get("WORKER_HEALTH_INTERVAL", "30"))
HEALTH_TIMEOUT = _ENV_HEALTH_TIMEOUT
AMAZON_CHECK_INTERVAL = _ENV_AMAZON_CHECK_INTERVAL
AMAZON_CHECK_ASIN = _ENV_AMAZON_CHECK_ASIN
_runtime_ver = 0.0

_lock = threading.Lock()
_probe_lock = threading.Lock()
_amz_check_lock = threading.Lock()
_cooldown_until = {}       # node_url -> wall-clock unix timestamp (time.time())
_online = {}               # node_url -> bool
_last_probe = 0.0          # wall-clock unix timestamp
_last_amazon_check = 0.0   # wall-clock unix timestamp
_check_started_at = 0.0    # wall-clock unix timestamp while check_all_amazon is running
_probe_started = False
_stats = {}                # node_url -> {ok, fail, last_error, latency_ms, amazon_latency_ms}
_local_cooldown_until = 0.0
_local_stats = {
    "ok": 0, "fail": 0, "last_error": None, "amazon_latency_ms": None,
    "last_checked_at": None, "blocked_since": None,
}


def reload_runtime_settings():
    """Hot-reload WORKER_NODES and cooldown/check intervals from SQLite across all processes."""
    global FALLBACK_LOCAL, LOCAL_COOLDOWN_SECONDS, WORKER_COOLDOWN_SECONDS
    global HEALTH_TIMEOUT, AMAZON_CHECK_INTERVAL, AMAZON_CHECK_ASIN, _runtime_ver
    config.reload_runtime_settings()
    try:
        saved = cache.kv_get("runtime_settings")
        if not isinstance(saved, dict):
            return
        ver = float(saved.get("version") or 0.0)
        if ver == _runtime_ver:
            return
        _runtime_ver = ver
        if saved.get("reset"):
            NODES[:] = list(_ENV_NODES)
            FALLBACK_LOCAL = _ENV_FALLBACK_LOCAL
            LOCAL_COOLDOWN_SECONDS = _ENV_LOCAL_COOLDOWN
            WORKER_COOLDOWN_SECONDS = _ENV_WORKER_COOLDOWN
            HEALTH_TIMEOUT = _ENV_HEALTH_TIMEOUT
            AMAZON_CHECK_INTERVAL = _ENV_AMAZON_CHECK_INTERVAL
            AMAZON_CHECK_ASIN = _ENV_AMAZON_CHECK_ASIN
            return
        if "worker_nodes" in saved and isinstance(saved["worker_nodes"], list):
            NODES[:] = [str(u).strip().rstrip("/") for u in saved["worker_nodes"] if str(u).strip().startswith(("http://", "https://"))]
        if "worker_fallback_local" in saved:
            FALLBACK_LOCAL = bool(saved["worker_fallback_local"])
        if "local_cooldown_seconds" in saved and saved["local_cooldown_seconds"] is not None:
            LOCAL_COOLDOWN_SECONDS = float(saved["local_cooldown_seconds"])
        if "worker_cooldown_seconds" in saved and saved["worker_cooldown_seconds"] is not None:
            WORKER_COOLDOWN_SECONDS = float(saved["worker_cooldown_seconds"])
        if "worker_health_timeout" in saved and saved["worker_health_timeout"] is not None:
            HEALTH_TIMEOUT = float(saved["worker_health_timeout"])
        if "amazon_check_interval" in saved and saved["amazon_check_interval"] is not None:
            AMAZON_CHECK_INTERVAL = float(saved["amazon_check_interval"])
        if "amazon_check_asin" in saved and saved["amazon_check_asin"]:
            AMAZON_CHECK_ASIN = str(saved["amazon_check_asin"]).strip().upper()
    except Exception:
        pass


def _load_state_locked():
    """Load shared cluster state from SQLite so all cPanel Passenger worker
    processes see the exact same cooldowns, online states, and speeds."""
    global _last_probe, _last_amazon_check, _local_cooldown_until, _check_started_at
    reload_runtime_settings()
    saved = cache.kv_get("worker_pool_state")
    if not isinstance(saved, dict):
        return
    if isinstance(saved.get("cooldown_until"), dict):
        _cooldown_until.clear()
        _cooldown_until.update(saved["cooldown_until"])
    if isinstance(saved.get("online"), dict):
        _online.clear()
        _online.update(saved["online"])
    if isinstance(saved.get("stats"), dict):
        _stats.clear()
        _stats.update(saved["stats"])
    if isinstance(saved.get("local_stats"), dict):
        _local_stats.update(saved["local_stats"])
    _local_cooldown_until = float(saved.get("local_cooldown_until") or 0.0)
    _last_probe = float(saved.get("last_probe") or 0.0)
    _last_amazon_check = float(saved.get("last_amazon_check") or 0.0)
    _check_started_at = float(saved.get("check_started_at") or 0.0)


def _save_state_locked():
    cache.kv_set("worker_pool_state", {
        "cooldown_until": _cooldown_until,
        "online": _online,
        "stats": _stats,
        "local_stats": _local_stats,
        "local_cooldown_until": _local_cooldown_until,
        "last_probe": _last_probe,
        "last_amazon_check": _last_amazon_check,
        "check_started_at": _check_started_at,
    })


def enabled():
    reload_runtime_settings()
    return bool(NODES)


def _node_stats(url):
    return _stats.setdefault(
        url,
        {
            "ok": 0, "fail": 0, "last_error": None,
            "latency_ms": None, "amazon_latency_ms": None,
            "last_checked_at": None, "offline_since": None, "blocked_since": None,
        },
    )


def _smooth_ms(old_ms, new_ms):
    if old_ms is None:
        return round(new_ms)
    return round(old_ms * 0.6 + new_ms * 0.4)


def local_is_healthy():
    with _lock:
        _load_state_locked()
        return time.time() >= _local_cooldown_until


def mark_local_ok(latency_ms=None):
    global _local_cooldown_until
    now = time.time()
    with _lock:
        _load_state_locked()
        _local_cooldown_until = 0.0
        _local_stats["ok"] += 1
        _local_stats["last_error"] = None
        _local_stats["last_checked_at"] = now
        _local_stats["blocked_since"] = None
        if latency_ms is not None:
            _local_stats["amazon_latency_ms"] = _smooth_ms(_local_stats["amazon_latency_ms"], latency_ms)
        _save_state_locked()


def mark_local_blocked(reason):
    global _local_cooldown_until
    now = time.time()
    with _lock:
        _load_state_locked()
        _local_cooldown_until = now + LOCAL_COOLDOWN_SECONDS
        _local_stats["fail"] += 1
        _local_stats["last_error"] = str(reason)[:200]
        _local_stats["last_checked_at"] = now
        if not _local_stats.get("blocked_since"):
            _local_stats["blocked_since"] = now
        _save_state_locked()


def _mark_ok(url, latency_ms=None):
    now = time.time()
    with _lock:
        _load_state_locked()
        _online[url] = True
        _cooldown_until.pop(url, None)
        st = _node_stats(url)
        st["ok"] += 1
        st["last_error"] = None
        st["last_checked_at"] = now
        st["offline_since"] = None
        st["blocked_since"] = None
        if latency_ms is not None:
            st["amazon_latency_ms"] = _smooth_ms(st["amazon_latency_ms"], latency_ms)
        _save_state_locked()


def _mark_offline(url, reason):
    now = time.time()
    with _lock:
        _load_state_locked()
        _online[url] = False
        st = _node_stats(url)
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]
        st["last_checked_at"] = now
        if not st.get("offline_since"):
            st["offline_since"] = now
        _save_state_locked()


def _mark_blocked(url, reason):
    now = time.time()
    with _lock:
        _load_state_locked()
        _online[url] = True
        _cooldown_until[url] = now + WORKER_COOLDOWN_SECONDS
        st = _node_stats(url)
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]
        st["last_checked_at"] = now
        st["offline_since"] = None
        if not st.get("blocked_since"):
            st["blocked_since"] = now
        _save_state_locked()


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
    now = time.time()
    with _lock:
        _load_state_locked()
        _online[url] = ok
        st = _node_stats(url)
        st["latency_ms"] = ms if ok else None
        st["last_checked_at"] = now
        if not ok:
            st["last_error"] = str(err)[:200]
            if not st.get("offline_since"):
                st["offline_since"] = now
        else:
            st["offline_since"] = None
            if st["last_error"] and _cooldown_until.get(url, 0.0) <= now:
                st["last_error"] = None
        _save_state_locked()
    return ok


def probe_all(force=False):
    """Fast parallel /health check (online/offline) across all worker nodes."""
    global _last_probe
    if not NODES:
        return
    with _probe_lock:
        with _lock:
            _load_state_locked()
            last_p = _last_probe
        now = time.time()
        if not force and last_p > 0.0 and (now - last_p) < 5.0:
            return
        with ThreadPoolExecutor(max_workers=min(10, len(NODES))) as pool:
            list(pool.map(_probe_one, NODES))
        with _lock:
            _load_state_locked()
            _last_probe = time.time()
            _save_state_locked()


def probe_local_amazon(asin=None, attempts=2):
    """Lightweight (~40 KB) Amazon check on local cPanel Direct IP (NO proxy).
    Kept strictly separate from `probe_proxy_amazon` so they never collide on the
    same rotating proxy gateway during parallel health checks."""
    from amazon import fetch as amz_fetch, sites

    asin = (asin or AMAZON_CHECK_ASIN).upper()
    site = sites.site("US")
    last_err = "Unknown error"
    last_ms = 0
    for attempt in range(1, max(1, attempts) + 1):
        t0 = time.perf_counter()
        sess = curl_requests.Session(impersonate=site["fingerprint"], timeout=12, use_thread_local_curl=False)
        try:
            sess.cookies.set("i18n-prefs", site["currency"], domain="." + site["domain"], path="/")
            sess.cookies.set(sites.locale_cookie(site), site["language"], domain="." + site["domain"], path="/")
            headers = {
                **amz_fetch.AJAX_HEADERS,
                **amz_fetch.USER_AGENTS.get(site["fingerprint"], {}),
                "accept-language": sites.accept_language(site["language"]),
                "referer": f"{site['base']}/dp/{asin}",
            }
            resp = sess.get(
                f"{site['base']}/gp/product/ajax/aodAjaxMain",
                params={"asin": asin, "pc": "dp", "experienceId": "aodAjaxMain"},
                headers=headers,
            )
            last_ms = round((time.perf_counter() - t0) * 1000)
            reason = amz_fetch._blocked_reason(resp)
            if reason:
                last_err = f"Amazon blocked: {reason}"
                continue
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code}"
                continue
            mark_local_ok(last_ms)
            return {"target": "local", "ok": True, "latency_ms": last_ms, "attempts": attempt, "error": None}
        except Exception as e:
            last_ms = round((time.perf_counter() - t0) * 1000)
            last_err = f"{type(e).__name__}: {e}"
        finally:
            try:
                sess.close()
            except Exception:
                pass

    mark_local_blocked(last_err)
    return {"target": "local", "ok": False, "latency_ms": last_ms, "attempts": attempts, "error": last_err}


def _probe_worker_amazon(url, asin=None, attempts=2):
    """Lightweight Amazon check on a worker node (tests both online status & Amazon speed).
    Retries up to `attempts` times before storing OFFLINE/COOLDOWN in SQLite."""
    asin = (asin or AMAZON_CHECK_ASIN).upper()
    last_state = "offline"
    last_err = "Unknown error"
    last_ms = 0
    for attempt in range(1, max(1, attempts) + 1):
        t0 = time.perf_counter()
        try:
            resp = _http_session().get(
                f"{url}/products/price-stock?products={asin}&country=US&fresh=true",
                headers={ROUTER_HOP_HEADER: "1", "Accept": "application/json", "User-Agent": "AmazonScraper-Check/1.0"},
                timeout=18,
            )
            last_ms = round((time.perf_counter() - t0) * 1000)
            status = resp.status_code
            body = resp.text or ""
        except Exception as e:
            last_ms = round((time.perf_counter() - t0) * 1000)
            last_state = "offline"
            last_err = f"{type(e).__name__}: {e}"
            continue

        if status in _OFFLINE_HTTP_CODES:
            last_state = "offline"
            last_err = f"HTTP {status} (offline/tunnel down)"
            continue
        if status >= 500 or looks_all_blocked(status, body):
            last_state = "cooldown"
            last_err = f"Amazon block (HTTP {status})"
            continue
        if status != 200:
            last_state = "cooldown"
            last_err = f"HTTP {status}"
            continue

        _mark_ok(url, last_ms)
        with _lock:
            _node_stats(url)["latency_ms"] = _node_stats(url)["latency_ms"] or last_ms
        return {"target": url, "ok": True, "state": "healthy", "latency_ms": last_ms, "attempts": attempt, "error": None}

    if last_state == "offline":
        _mark_offline(url, last_err)
    else:
        _mark_blocked(url, last_err)
    return {"target": url, "ok": False, "state": last_state, "latency_ms": last_ms, "attempts": attempts, "error": last_err}


def probe_proxy_amazon(idx, asin=None, attempts=2):
    """Test a specific configured proxy index against Amazon up to `attempts` times
    (fresh session each try so rotating proxies get a new IP) before storing status in DB."""
    from amazon import fetch as amz_fetch, sites

    if idx < 0 or idx >= len(config.AMAZON_PROXIES):
        return {"target": f"proxy:{idx}", "ok": False, "error": "Invalid proxy index"}
    proxy_url = config.AMAZON_PROXIES[idx]
    asin = (asin or AMAZON_CHECK_ASIN).upper()
    site = sites.site("US")
    last_state = "offline"
    last_err = "Unknown error"
    last_ms = 0
    for attempt in range(1, max(1, attempts) + 1):
        if attempt > 1:
            time.sleep(0.4)
        t0 = time.perf_counter()
        sess = curl_requests.Session(impersonate=site["fingerprint"], timeout=15, use_thread_local_curl=False)
        try:
            sess.proxies = {"http": proxy_url, "https": proxy_url}
            sess.cookies.set("i18n-prefs", site["currency"], domain="." + site["domain"], path="/")
            sess.cookies.set(sites.locale_cookie(site), site["language"], domain="." + site["domain"], path="/")
            headers = {
                **amz_fetch.AJAX_HEADERS,
                **amz_fetch.USER_AGENTS.get(site["fingerprint"], {}),
                "accept-language": sites.accept_language(site["language"]),
                "referer": f"{site['base']}/dp/{asin}",
            }
            resp = sess.get(
                f"{site['base']}/gp/product/ajax/aodAjaxMain",
                params={"asin": asin, "pc": "dp", "experienceId": "aodAjaxMain"},
                headers=headers,
            )
            last_ms = round((time.perf_counter() - t0) * 1000)
            reason = amz_fetch._blocked_reason(resp)
            if reason:
                last_state = "cooldown"
                last_err = f"Amazon blocked: {reason}"
                continue
            if resp.status_code != 200:
                last_state = "offline"
                last_err = f"HTTP {resp.status_code}"
                continue
            config.mark_proxy_ok(proxy_url, last_ms)
            return {"target": f"proxy:{idx}", "ok": True, "state": "healthy", "latency_ms": last_ms, "attempts": attempt, "error": None}
        except Exception as e:
            last_ms = round((time.perf_counter() - t0) * 1000)
            last_state = "offline"
            last_err = f"{type(e).__name__}: {e}"
        finally:
            try:
                sess.close()
            except Exception:
                pass

    if last_state == "cooldown":
        config.mark_proxy_blocked(proxy_url, last_err)
    else:
        config.mark_proxy_offline(proxy_url, last_err)
    return {"target": f"proxy:{idx}", "ok": False, "state": last_state, "latency_ms": last_ms, "attempts": attempts, "error": last_err}


def check_all_amazon(asin=None):
    """Run a live lightweight Amazon check across cPanel (local), each proxy,
    and all worker nodes in parallel. Updates active/offline/cooldown states & speeds."""
    global _last_amazon_check, _last_probe, _check_started_at
    asin = (asin or AMAZON_CHECK_ASIN).upper()
    with _amz_check_lock:
        with _lock:
            _load_state_locked()
            _check_started_at = time.time()
            _save_state_locked()
        try:
            tasks = [("local", None)] + [("worker", u) for u in NODES]
            if config.AMAZON_PROXIES:
                tasks.append(("proxies_seq", None))

            def _run(item):
                kind, arg = item
                if kind == "local":
                    return [probe_local_amazon(asin)]
                if kind == "proxies_seq":
                    return [probe_proxy_amazon(i, asin) for i in range(len(config.AMAZON_PROXIES))]
                return [_probe_worker_amazon(arg, asin)]

            with ThreadPoolExecutor(max_workers=min(10, len(tasks))) as pool:
                nested = list(pool.map(_run, tasks))
            results = [r for grp in nested for r in grp]
        finally:
            now = time.time()
            with _lock:
                _load_state_locked()
                _last_amazon_check = now
                _last_probe = now
                _check_started_at = 0.0
                _save_state_locked()
        return {
            "checked_asin": asin,
            "results": results,
            "workers": status(refresh=False),
        }


def _recheck_expiring_cooldowns():
    """Proactively re-test any server whose cooldown has <= 60s remaining BEFORE
    it expires, so still-blocked servers get re-extended and never hit user requests."""
    now = time.time()
    due_local = False
    due_workers = []
    with _lock:
        _load_state_locked()
        if 0 < (_local_cooldown_until - now) <= 60.0:
            due_local = True
        for url in NODES:
            rem = _cooldown_until.get(url, 0.0) - now
            if 0 < rem <= 60.0:
                due_workers.append(url)
    if due_local:
        probe_local_amazon()
    if due_workers:
        with ThreadPoolExecutor(max_workers=min(5, len(due_workers))) as pool:
            list(pool.map(_probe_worker_amazon, due_workers))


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
                now = time.time()
                with _lock:
                    _load_state_locked()
                    last_chk = _last_amazon_check
                if last_chk == 0.0 or (now - last_chk) >= AMAZON_CHECK_INTERVAL:
                    check_all_amazon()
                else:
                    probe_all(force=True)
                    _recheck_expiring_cooldowns()
            except Exception:
                pass
            time.sleep(max(10.0, HEALTH_INTERVAL))

    threading.Thread(target=_loop, name="worker-health-probe", daemon=True).start()


def best_route_order():
    """Return ordered list of healthy targets ('local' and/or worker URLs) sorted
    by fastest measured Amazon speed (`amazon_latency_ms`) first.

    Offline nodes and servers in cooldown are excluded completely so real
    requests never waste time on down or blocked servers.
    """
    _ensure_background_probe()
    with _lock:
        _load_state_locked()
        never_probed = bool(NODES) and _last_probe == 0.0
    if never_probed:
        probe_all(force=True)

    now = time.time()
    candidates = []
    proxy_healthy_ms = None
    if config.AMAZON_PROXIES:
        healthy_px = [p for p in config.proxy_statuses() if p.get("state") == "healthy"]
        if healthy_px:
            ms_vals = [p["latency_ms"] for p in healthy_px if p.get("latency_ms") is not None]
            proxy_healthy_ms = min(ms_vals) if ms_vals else 1500
    with _lock:
        _load_state_locked()
        if proxy_healthy_ms is not None:
            candidates.append(("local", proxy_healthy_ms))
        elif now >= _local_cooldown_until:
            lms = _local_stats["amazon_latency_ms"]
            candidates.append(("local", lms if lms is not None else 1500))
        for url in NODES:
            if _online.get(url, False) is not True:
                continue
            if _cooldown_until.get(url, 0.0) > now:
                continue
            st = _node_stats(url)
            wms = st["amazon_latency_ms"]
            if wms is None:
                wms = (st["latency_ms"] or 500) + 2000
            candidates.append((url, wms))

    candidates.sort(key=lambda pair: pair[1])
    return [target for target, _ in candidates]


def looks_all_blocked(status_code, body_text):
    """Detect HTTP 200 bulk/price-stock responses where every item failed with an
    Amazon block (e.g. 503 dogs page), so we can trigger cooldown & failover."""
    if status_code != 200 or not body_text:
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


def forward_one(base, path, query_string):
    """Forward GET `path?query_string` to a single specific worker `base`.
    Returns (status_code, body_text, base) on success (including 400/404),
    or None if offline/blocked (updating state + cooldown automatically)."""
    qs = f"?{query_string}" if query_string else ""
    url = f"{base}{path}{qs}"
    t0 = time.perf_counter()
    try:
        resp = _http_session().get(
            url,
            headers={
                ROUTER_HOP_HEADER: "1",
                "Accept": "application/json",
                "User-Agent": "AmazonScraper-Router/1.0",
            },
            timeout=READ_TIMEOUT,
        )
        ms = round((time.perf_counter() - t0) * 1000)
        status_code = resp.status_code
        body = resp.text or ""
    except Exception as e:
        _mark_offline(base, f"{type(e).__name__}: {e}")
        return None

    if status_code in (400, 404):
        _mark_ok(base)
        return status_code, body, base
    if status_code in _OFFLINE_HTTP_CODES:
        _mark_offline(base, f"HTTP {status_code} (offline/tunnel down)")
        return None
    if status_code >= 500:
        _mark_blocked(base, f"HTTP {status_code}")
        return None
    if looks_all_blocked(status_code, body):
        _mark_blocked(base, "Amazon block in bulk response")
        return None

    _mark_ok(base, ms)
    return status_code, body, base


def forward(path, query_string):
    """Try forwarding to healthy online worker nodes in fastest-first order."""
    for target in best_route_order():
        if target == "local":
            continue
        res = forward_one(target, path, query_string)
        if res is not None:
            return res
    return None


def _proxy_label(url, idx):
    host = url.split("://", 1)[-1]
    if "@" in host:
        host = host.split("@", 1)[1]
    host = host.split("/", 1)[0]
    return f"Proxy #{idx + 1} ({host})"


def _fmt_ts(ts):
    if not ts:
        return None
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def status(refresh=True):
    """Live health, speed & priority ranking summary of cPanel + all worker nodes."""
    global _check_started_at
    if NODES:
        if refresh:
            probe_all(force=False)
        _ensure_background_probe()

    now = time.time()
    order = best_route_order() if NODES else (["local"] if local_is_healthy() else [])
    rank_map = {t: i + 1 for i, t in enumerate(order)}

    with _lock:
        _load_state_locked()
        rt = cache.kv_get("runtime_settings")
        node_names = rt.get("node_names") if (isinstance(rt, dict) and not rt.get("reset") and isinstance(rt.get("node_names"), dict)) else {}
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
                "name": (node_names.get(url) or "").strip() or None,
                "state": state,
                "online": bool(is_up),
                "priority_rank": rank_map.get(url),
                "latency_ms": st["latency_ms"],
                "amazon_latency_ms": st["amazon_latency_ms"],
                "cooldown_remaining_s": round(cd, 1),
                "last_checked_at": _fmt_ts(st.get("last_checked_at")),
                "offline_since": _fmt_ts(st.get("offline_since")) if state == "offline" else None,
                "blocked_since": _fmt_ts(st.get("blocked_since")) if state == "cooldown" else None,
                "ok": st["ok"],
                "fail": st["fail"],
                "last_error": st["last_error"],
            })

        proxies_info = config.proxy_statuses()
        healthy_px = [p for p in proxies_info if p.get("state") == "healthy"]
        fastest_px = min(healthy_px, key=lambda p: p["latency_ms"] if p.get("latency_ms") is not None else 999999) if healthy_px else None
        local_cd = max(0.0, _local_cooldown_until - now)
        local_info = {
            "state": "cooldown" if local_cd > 0 else "healthy",
            "priority_rank": rank_map.get("local"),
            "amazon_latency_ms": _local_stats["amazon_latency_ms"],
            "egress_latency_ms": fastest_px["latency_ms"] if fastest_px else _local_stats["amazon_latency_ms"],
            "egress_mode": "proxy" if fastest_px else "direct",
            "fastest_proxy_id": fastest_px["id"] if fastest_px else None,
            "cooldown_remaining_s": round(local_cd, 1),
            "last_checked_at": _fmt_ts(_local_stats.get("last_checked_at")),
            "blocked_since": _fmt_ts(_local_stats.get("blocked_since")) if local_cd > 0 else None,
            "proxy_configured": bool(config.AMAZON_PROXY),
            "proxy_count": len(config.AMAZON_PROXIES),
            "ok": _local_stats["ok"],
            "fail": _local_stats["fail"],
            "last_error": _local_stats["last_error"],
        }
        in_progress = _check_started_at > 0 and (now - _check_started_at) < 90.0
        if refresh and not in_progress and (_last_amazon_check == 0.0 or (now - _last_amazon_check) >= AMAZON_CHECK_INTERVAL):
            _check_started_at = now
            _save_state_locked()
            in_progress = True
            threading.Thread(target=check_all_amazon, name="auto-amazon-check", daemon=True).start()
        age = round(now - _last_amazon_check, 1) if _last_amazon_check > 0 else None
        next_in = round(max(0.0, (_last_amazon_check + AMAZON_CHECK_INTERVAL) - now), 1) if _last_amazon_check > 0 else 0.0
        next_ping_in = round(max(0.0, (_last_probe + HEALTH_INTERVAL) - now), 1) if _last_probe > 0 else 0.0
        return {
            "enabled": bool(NODES),
            "strategy": "fastest-healthy-first",
            "local_cooldown_seconds": int(LOCAL_COOLDOWN_SECONDS),
            "worker_cooldown_seconds": int(WORKER_COOLDOWN_SECONDS),
            "proxy_cooldown_seconds": int(config.PROXY_COOLDOWN_SECONDS),
            "health_interval_s": int(HEALTH_INTERVAL),
            "amazon_check_interval_s": int(AMAZON_CHECK_INTERVAL),
            "check_in_progress": in_progress,
            "last_amazon_check_at": _fmt_ts(_last_amazon_check) if _last_amazon_check > 0 else None,
            "last_amazon_check_ago_s": age,
            "next_check_in_s": next_in,
            "next_ping_in_s": next_ping_in,
            "next_check_at": _fmt_ts(_last_amazon_check + AMAZON_CHECK_INTERVAL) if _last_amazon_check > 0 else None,
            "route_order": order,
            "local": local_info,
            "proxies": proxies_info,
            "online_count": sum(1 for n in out if n["online"]),
            "total_count": len(out),
            "nodes": out,
        }
