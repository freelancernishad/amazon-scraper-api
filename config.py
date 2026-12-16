"""Configuration for the Amazon Scraper. Everything can be set with an
environment variable; the defaults work out of the box.

    PORT          port the API listens on (default 8000)
    AMAZON_PROXY  proxy URL for every request, e.g. http://user:pass@host:port
                  (default: none — direct). The US, UK, German, French,
                  Indian, Canadian … storefronts answer direct requests, so you
                  very likely don't need this. Two exceptions: amazon.co.jp and
                  amazon.com.au only serve visitors from their own country —
                  for country=JP / country=AU set a proxy that exits in Japan /
                  Australia. A residential proxy also helps if you run very
                  high volumes from one IP.

Everything else below is a plain constant with a working default — edit it
here if you need to.
"""
import os
import threading
import time

PORT = int(os.environ.get("PORT", "8000"))

# Retry policy for transport errors and blocks (every request).
MAX_RETRIES = 3
RETRY_BACKOFF = 2          # seconds, multiplied by the attempt number

# Supports a single proxy URL OR multiple comma-separated proxy URLs
# (rotates round-robin across healthy proxies only; skips offline/cooldown proxies).
_RAW_PROXY = os.environ.get("AMAZON_PROXY") or ""
_ENV_PROXIES = [p.strip().rstrip("/") for p in _RAW_PROXY.split(",") if p.strip()]
_ENV_PROXY_COOLDOWN = float(os.environ.get("PROXY_COOLDOWN_SECONDS", "1800"))
AMAZON_PROXIES = list(_ENV_PROXIES)
AMAZON_PROXY = AMAZON_PROXIES[0] if AMAZON_PROXIES else None
PROXY_COOLDOWN_SECONDS = _ENV_PROXY_COOLDOWN

_proxy_lock = threading.Lock()
_proxy_idx = 0
_proxy_info = {}  # url -> {state, cooldown_until (wall time), latency_ms, ok, fail, last_error}
_runtime_ver = 0.0
_recent_egress = []  # list of (perf_counter_ts, proxy_url_or_none)


def record_used_egress(proxy_url):
    """Record the exact proxy URL (or None for Direct IP) used by a local Amazon request."""
    now = time.perf_counter()
    with _proxy_lock:
        _recent_egress.append((now, proxy_url))
        if len(_recent_egress) > 64:
            del _recent_egress[:-32]


def _short_proxy_label(url, proxy_names):
    if not url:
        return "cPanel Direct IP"
    custom = (proxy_names.get(url) or "").strip()
    if custom:
        return f"cPanel · {custom}"
    try:
        idx = AMAZON_PROXIES.index(url)
        return f"cPanel · Proxy #{idx + 1}"
    except ValueError:
        host = url.split("://", 1)[-1].split("@", 1)[-1].split("/", 1)[0]
        return f"cPanel · {host}"


def describe_recent_egress(since_ts):
    """Return human-readable label of which proxy (or cPanel Direct IP) served a local request."""
    proxy_names = {}
    try:
        import cache as _cache
        rt = _cache.kv_get("runtime_settings")
        if isinstance(rt, dict) and not rt.get("reset") and isinstance(rt.get("proxy_names"), dict):
            proxy_names = rt["proxy_names"]
    except Exception:
        pass
    with _proxy_lock:
        used = [u for ts, u in _recent_egress if ts >= since_ts]
    if not used:
        return "cPanel Direct IP" if not AMAZON_PROXIES else "cPanel (Proxy)"
    uniq = list(dict.fromkeys(used))
    labels = [_short_proxy_label(u, proxy_names) for u in uniq]
    if len(labels) == 1:
        return labels[0]
    if len(labels) == 2:
        p2 = labels[1].replace("cPanel · ", "")
        return f"{labels[0]}, {p2}"
    return f"cPanel · {len(labels)} Proxies"


def reload_runtime_settings():
    """Hot-reload AMAZON_PROXIES and PROXY_COOLDOWN_SECONDS from SQLite if changed."""
    global AMAZON_PROXIES, AMAZON_PROXY, PROXY_COOLDOWN_SECONDS, _runtime_ver
    try:
        import cache as _cache
        saved = _cache.kv_get("runtime_settings")
        if not isinstance(saved, dict):
            return
        ver = float(saved.get("version") or 0.0)
        if ver == _runtime_ver:
            return
        _runtime_ver = ver
        if saved.get("reset"):
            AMAZON_PROXIES[:] = list(_ENV_PROXIES)
            PROXY_COOLDOWN_SECONDS = _ENV_PROXY_COOLDOWN
        else:
            if "amazon_proxies" in saved and isinstance(saved["amazon_proxies"], list):
                AMAZON_PROXIES[:] = [str(p).strip().rstrip("/") for p in saved["amazon_proxies"] if str(p).strip()]
            if "proxy_cooldown_seconds" in saved and saved["proxy_cooldown_seconds"] is not None:
                PROXY_COOLDOWN_SECONDS = float(saved["proxy_cooldown_seconds"])
        AMAZON_PROXY = AMAZON_PROXIES[0] if AMAZON_PROXIES else None
    except Exception:
        pass


def _load_proxy_info():
    """Sync per-proxy state from shared SQLite so all cPanel worker processes see it."""
    reload_runtime_settings()
    try:
        import cache as _cache
        saved = _cache.kv_get("proxy_state")
        if isinstance(saved, dict):
            _proxy_info.update(saved)
    except Exception:
        pass


def _save_proxy_info():
    try:
        import cache as _cache
        _cache.kv_set("proxy_state", _proxy_info)
    except Exception:
        pass


def _pinfo(url):
    return _proxy_info.setdefault(
        url,
        {
            "state": "untested", "cooldown_until": 0.0, "latency_ms": None,
            "ok": 0, "fail": 0, "last_error": None,
            "last_checked_at": None, "offline_since": None,
        },
    )


def mark_proxy_ok(url, latency_ms=None):
    if not url:
        return
    now = time.time()
    with _proxy_lock:
        _load_proxy_info()
        st = _pinfo(url)
        st["state"] = "healthy"
        st["cooldown_until"] = 0.0
        st["ok"] += 1
        st["last_error"] = None
        st["last_checked_at"] = now
        st["offline_since"] = None
        if latency_ms is not None:
            st["latency_ms"] = round(latency_ms)
        _save_proxy_info()


def mark_proxy_offline(url, reason):
    if not url:
        return
    now = time.time()
    with _proxy_lock:
        _load_proxy_info()
        st = _pinfo(url)
        st["state"] = "offline"
        st["cooldown_until"] = now + PROXY_COOLDOWN_SECONDS
        st["latency_ms"] = None
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]
        st["last_checked_at"] = now
        if not st.get("offline_since"):
            st["offline_since"] = now
        _save_proxy_info()


def mark_proxy_blocked(url, reason):
    if not url:
        return
    now = time.time()
    with _proxy_lock:
        _load_proxy_info()
        st = _pinfo(url)
        st["state"] = "cooldown"
        st["cooldown_until"] = now + PROXY_COOLDOWN_SECONDS
        st["fail"] += 1
        st["last_error"] = str(reason)[:200]
        st["last_checked_at"] = now
        if not st.get("offline_since"):
            st["offline_since"] = now
        _save_proxy_info()


def next_amazon_proxy():
    """Return the next healthy proxy URL in round-robin order (skips offline/cooldown proxies)."""
    global _proxy_idx
    with _proxy_lock:
        _load_proxy_info()
        if not AMAZON_PROXIES:
            return None
        if len(AMAZON_PROXIES) == 1:
            return AMAZON_PROXIES[0]
        now = time.time()
        healthy = [u for u in AMAZON_PROXIES if _pinfo(u)["cooldown_until"] <= now]
        pool = healthy if healthy else AMAZON_PROXIES
        proxy = pool[_proxy_idx % len(pool)]
        _proxy_idx += 1
        return proxy


def proxy_statuses():
    """Return masked per-proxy health/cooldown status list for /health & /docs."""
    now = time.time()
    out = []
    proxy_names = {}
    try:
        import cache as _cache
        rt = _cache.kv_get("runtime_settings")
        if isinstance(rt, dict) and not rt.get("reset") and isinstance(rt.get("proxy_names"), dict):
            proxy_names = rt["proxy_names"]
    except Exception:
        pass
    with _proxy_lock:
        _load_proxy_info()
        for i, url in enumerate(AMAZON_PROXIES):
            st = _pinfo(url)
            cd = max(0.0, st["cooldown_until"] - now)
            state = st["state"]
            if cd <= 0 and state in ("cooldown", "offline"):
                state = "untested"
            host = url.split("://", 1)[-1]
            if "@" in host:
                host = host.split("@", 1)[1]
            host = host.split("/", 1)[0]
            custom_name = (proxy_names.get(url) or "").strip() or None
            label = f"{custom_name} ({host})" if custom_name else f"Proxy #{i + 1} ({host})"
            lca = st.get("last_checked_at")
            ofs = st.get("offline_since")
            out.append({
                "id": f"proxy:{i}",
                "name": custom_name,
                "label": label,
                "state": state,
                "cooldown_remaining_s": round(cd, 1),
                "latency_ms": st["latency_ms"],
                "last_checked_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(lca)) if lca else None,
                "offline_since": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ofs)) if (ofs and state in ("offline", "cooldown")) else None,
                "ok": st["ok"],
                "fail": st["fail"],
                "last_error": st["last_error"],
            })
    return out


# With a proxy set, every session goes through it (the package asks for a
# per-country exit; one proxy serves them all). Without it: direct.
AMAZON_PROXY_COUNTRY = "any" if AMAZON_PROXY else None
# Where a new session's traffic leaves from when no AMAZON_PROXY is set:
# "direct" = this machine's own IP. ("datacenter" / "residential" name the
# two exit pools the hosted service runs on; with AMAZON_PROXY they all
# resolve to that one proxy.)
AMAZON_EGRESS = "direct"
AMAZON_DATACENTER_FAILURES = 2   # failures before a marketplace moves to the fallback proxy for good


def amazon_country_proxy(country):
    """The next proxy for a session (None = direct)."""
    return next_amazon_proxy()


def amazon_datacenter_proxy():
    """The datacenter exit (the hosted service's default); here next AMAZON_PROXY."""
    return next_amazon_proxy()


def amazon_fallback_proxy(country):
    """The proxy a marketplace moves to after repeated blocks (None = none)."""
    return next_amazon_proxy()


# ---- added by the sync: defaults for a direct run ----
AMAZON_GATEWAY_EXITS = None
AMAZON_GATEWAY_FAILURES = 2
AMAZON_GATEWAY_PAUSE = 600
AMAZON_GATEWAY_WINDOW = 60
AMAZON_SESSION_MAX_AGE = 1800
AMAZON_SESSION_USES = 40
def gateway_exit(exit=None):
    return None

