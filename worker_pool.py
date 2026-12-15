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


NODES = _parse_nodes()
FALLBACK_LOCAL = os.environ.get("WORKER_FALLBACK_LOCAL", "true").strip().lower() not in ("0", "false", "no", "off")
READ_TIMEOUT = float(os.environ.get("WORKER_READ_TIMEOUT", "45"))
LOCAL_COOLDOWN_SECONDS = float(os.environ.get("LOCAL_COOLDOWN_SECONDS", "1800"))
WORKER_COOLDOWN_SECONDS = float(os.environ.get("WORKER_COOLDOWN_SECONDS", "900"))
HEALTH_INTERVAL = float(os.environ.get("WORKER_HEALTH_INTERVAL", "30"))
HEALTH_TIMEOUT = float(os.environ.get("WORKER_HEALTH_TIMEOUT", "3"))
AMAZON_CHECK_INTERVAL = float(os.environ.get("AMAZON_CHECK_INTERVAL", "600"))
AMAZON_CHECK_ASIN = (os.environ.get("AMAZON_CHECK_ASIN") or "B07QSFHT27").strip().upper()

_lock = threading.Lock()
_probe_lock = threading.Lock()
_amz_check_lock = threading.Lock()
_cooldown_until = {}       # node_url -> monotonic timestamp
_online = {}               # node_url -> bool
_last_probe = 0.0
_last_amazon_check = 0.0
_probe_started = False
_stats = {}                # node_url -> {ok, fail, last_error, latency_ms, amazon_latency_ms}
_local_cooldown_until = 0.0
_local_stats = {"ok": 0, "fail": 0, "last_error": None, "amazon_latency_ms": None}


def enabled():
    return bool(NODES)


def _node_stats(url):
    return _stats.setdefault(
        url,
        {"ok": 0, "fail": 0, "last_error": None, "latency_ms": None, "amazon_latency_ms": None},
    )


def _smooth_ms(old_ms, new_ms):
    if old_ms is None:
        return round(new_ms)
    return round(old_ms * 0.6 + new_ms * 0.4)


def local_is_healthy():
    with _lock:
        return time.monotonic() >= _local_cooldown_until


def mark_local_ok(latency_ms=None):
    global _local_cooldown_until
    with _lock:
        _local_cooldown_until = 0.0
        _local_stats["ok"] += 1
        _local_stats["last_error"] = None
        if latency_ms is not None:
            _local_stats["amazon_latency_ms"] = _smooth_ms(_local_stats["amazon_latency_ms"], latency_ms)


def mark_local_blocked(reason):
    global _local_cooldown_until
    with _lock:
        _local_cooldown_until = time.monotonic() + LOCAL_COOLDOWN_SECONDS
        _local_stats["fail"] += 1
        _local_stats["last_error"] = str(reason)[:200]


def _mark_ok(url, latency_ms=None):
    with _lock:
        _online[url] = True
        _cooldown_until.pop(url, None)
        st = _node_stats(url)
        st["ok"] += 1
        st["last_error"] = None
        if latency_ms is not None:
            st["amazon_latency_ms"] = _smooth_ms(st["amazon_latency_ms"], latency_ms)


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
        elif st["last_error"] and _cooldown_until.get(url, 0.0) <= time.monotonic():
            st["last_error"] = None
    return ok


def probe_all(force=False):
    """Fast parallel /health check (online/offline) across all worker nodes."""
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


def probe_local_amazon(asin=None):
    """Lightweight (~40 KB) Amazon check on local cPanel (using configured AMAZON_PROXY if set)."""
    from amazon import fetch as amz_fetch, sites

    asin = (asin or AMAZON_CHECK_ASIN).upper()
    site = sites.site("US")
    proxy_url = config.next_amazon_proxy()
    t0 = time.perf_counter()
    sess = curl_requests.Session(impersonate=site["fingerprint"], timeout=15, use_thread_local_curl=False)
    try:
        if proxy_url:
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
        ms = round((time.perf_counter() - t0) * 1000)
        reason = amz_fetch._blocked_reason(resp)
        if reason:
            mark_local_blocked(f"Amazon blocked: {reason}")
            return {"target": "local", "ok": False, "latency_ms": ms, "error": f"Amazon blocked: {reason}"}
        if resp.status_code != 200:
            mark_local_blocked(f"HTTP {resp.status_code}")
            return {"target": "local", "ok": False, "latency_ms": ms, "error": f"HTTP {resp.status_code}"}
        mark_local_ok(ms)
        return {"target": "local", "ok": True, "latency_ms": ms, "error": None}
    except Exception as e:
        ms = round((time.perf_counter() - t0) * 1000)
        err = f"{type(e).__name__}: {e}"
        mark_local_blocked(err)
        return {"target": "local", "ok": False, "latency_ms": ms, "error": err}
    finally:
        try:
            sess.close()
        except Exception:
            pass


def _probe_worker_amazon(url, asin=None):
    """Lightweight Amazon check on a worker node (tests both online status & Amazon speed)."""
    asin = (asin or AMAZON_CHECK_ASIN).upper()
    t0 = time.perf_counter()
    try:
        resp = _http_session().get(
            f"{url}/products/price-stock?products={asin}&country=US&fresh=true",
            headers={ROUTER_HOP_HEADER: "1", "Accept": "application/json", "User-Agent": "AmazonScraper-Check/1.0"},
            timeout=20,
        )
        ms = round((time.perf_counter() - t0) * 1000)
        status = resp.status_code
        body = resp.text or ""
    except Exception as e:
        ms = round((time.perf_counter() - t0) * 1000)
        err = f"{type(e).__name__}: {e}"
        _mark_offline(url, err)
        return {"target": url, "ok": False, "state": "offline", "latency_ms": ms, "error": err}

    if status in _OFFLINE_HTTP_CODES:
        _mark_offline(url, f"HTTP {status} (offline/tunnel down)")
        return {"target": url, "ok": False, "state": "offline", "latency_ms": ms, "error": f"HTTP {status}"}
    if status >= 500 or looks_all_blocked(status, body):
        _mark_blocked(url, f"Amazon block (HTTP {status})")
        return {"target": url, "ok": False, "state": "cooldown", "latency_ms": ms, "error": f"Amazon block (HTTP {status})"}
    if status != 200:
        _mark_blocked(url, f"HTTP {status}")
        return {"target": url, "ok": False, "state": "cooldown", "latency_ms": ms, "error": f"HTTP {status}"}

    _mark_ok(url, ms)
    with _lock:
        _node_stats(url)["latency_ms"] = _node_stats(url)["latency_ms"] or ms
    return {"target": url, "ok": True, "state": "healthy", "latency_ms": ms, "error": None}


def probe_proxy_amazon(idx, asin=None):
    """Test a specific configured proxy index against Amazon and update its real status."""
    from amazon import fetch as amz_fetch, sites

    if idx < 0 or idx >= len(config.AMAZON_PROXIES):
        return {"target": f"proxy:{idx}", "ok": False, "error": "Invalid proxy index"}
    proxy_url = config.AMAZON_PROXIES[idx]
    asin = (asin or AMAZON_CHECK_ASIN).upper()
    site = sites.site("US")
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
        ms = round((time.perf_counter() - t0) * 1000)
        reason = amz_fetch._blocked_reason(resp)
        if reason:
            config.mark_proxy_blocked(proxy_url, f"Amazon blocked: {reason}")
            return {"target": f"proxy:{idx}", "ok": False, "state": "cooldown", "latency_ms": ms, "error": f"Amazon blocked: {reason}"}
        if resp.status_code != 200:
            config.mark_proxy_offline(proxy_url, f"HTTP {resp.status_code}")
            return {"target": f"proxy:{idx}", "ok": False, "state": "offline", "latency_ms": ms, "error": f"HTTP {resp.status_code}"}
        config.mark_proxy_ok(proxy_url, ms)
        return {"target": f"proxy:{idx}", "ok": True, "state": "healthy", "latency_ms": ms, "error": None}
    except Exception as e:
        ms = round((time.perf_counter() - t0) * 1000)
        err = f"{type(e).__name__}: {e}"
        config.mark_proxy_offline(proxy_url, err)
        return {"target": f"proxy:{idx}", "ok": False, "state": "offline", "latency_ms": ms, "error": err}
    finally:
        try:
            sess.close()
        except Exception:
            pass


def check_all_amazon(asin=None):
    """Run a live lightweight Amazon check across cPanel (local), each proxy,
    and all worker nodes in parallel. Updates active/offline/cooldown states & speeds."""
    global _last_amazon_check, _last_probe
    asin = (asin or AMAZON_CHECK_ASIN).upper()
    with _amz_check_lock:
        tasks = (
            [("local", None)]
            + [("proxy", i) for i in range(len(config.AMAZON_PROXIES))]
            + [("worker", u) for u in NODES]
        )

        def _run(item):
            kind, arg = item
            if kind == "local":
                return probe_local_amazon(asin)
            if kind == "proxy":
                return probe_proxy_amazon(arg, asin)
            return _probe_worker_amazon(arg, asin)

        with ThreadPoolExecutor(max_workers=min(10, len(tasks))) as pool:
            results = list(pool.map(_run, tasks))
        now = time.monotonic()
        _last_amazon_check = now
        _last_probe = now
        return {
            "checked_asin": asin,
            "results": results,
            "workers": status(refresh=False),
        }


def _recheck_expiring_cooldowns():
    """Proactively re-test any server whose cooldown has <= 60s remaining BEFORE
    it expires, so still-blocked servers get re-extended and never hit user requests."""
    now = time.monotonic()
    due_local = False
    due_workers = []
    with _lock:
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
                now = time.monotonic()
                if _last_amazon_check == 0.0 or (now - _last_amazon_check) >= AMAZON_CHECK_INTERVAL:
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
        never_probed = bool(NODES) and _last_probe == 0.0
    if never_probed:
        probe_all(force=True)

    now = time.monotonic()
    candidates = []
    with _lock:
        if now >= _local_cooldown_until:
            # Default local speed slightly lower (1500ms) when unmeasured so local is tried first until measured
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
                # Fallback to ping + 2000ms estimate until Amazon speed is measured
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


def status(refresh=True):
    """Live health, speed & priority ranking summary of cPanel + all worker nodes."""
    if NODES:
        if refresh:
            probe_all(force=False)
        _ensure_background_probe()

    now = time.monotonic()
    order = best_route_order() if NODES else (["local"] if local_is_healthy() else [])
    rank_map = {t: i + 1 for i, t in enumerate(order)}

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
                "priority_rank": rank_map.get(url),
                "latency_ms": st["latency_ms"],
                "amazon_latency_ms": st["amazon_latency_ms"],
                "cooldown_remaining_s": round(cd, 1),
                "ok": st["ok"],
                "fail": st["fail"],
                "last_error": st["last_error"],
            })

        local_cd = max(0.0, _local_cooldown_until - now)
        local_info = {
            "state": "cooldown" if local_cd > 0 else "healthy",
            "priority_rank": rank_map.get("local"),
            "amazon_latency_ms": _local_stats["amazon_latency_ms"],
            "cooldown_remaining_s": round(local_cd, 1),
            "proxy_configured": bool(config.AMAZON_PROXY),
            "proxy_count": len(config.AMAZON_PROXIES),
            "ok": _local_stats["ok"],
            "fail": _local_stats["fail"],
            "last_error": _local_stats["last_error"],
        }
        proxies_info = config.proxy_statuses()
        age = round(now - _last_amazon_check, 1) if _last_amazon_check > 0 else None
        return {
            "enabled": bool(NODES),
            "strategy": "fastest-healthy-first",
            "local_cooldown_seconds": int(LOCAL_COOLDOWN_SECONDS),
            "worker_cooldown_seconds": int(WORKER_COOLDOWN_SECONDS),
            "amazon_check_interval_s": int(AMAZON_CHECK_INTERVAL),
            "last_amazon_check_ago_s": age,
            "route_order": order,
            "local": local_info,
            "proxies": proxies_info,
            "online_count": sum(1 for n in out if n["online"]),
            "total_count": len(out),
            "nodes": out,
        }
