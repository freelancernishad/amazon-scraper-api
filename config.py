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

PORT = int(os.environ.get("PORT", "8000"))

# Retry policy for transport errors and blocks (every request).
MAX_RETRIES = 3
RETRY_BACKOFF = 2          # seconds, multiplied by the attempt number

# Supports a single proxy URL OR multiple comma-separated proxy URLs
# (rotates round-robin on every new session and every block retry).
_RAW_PROXY = os.environ.get("AMAZON_PROXY") or ""
AMAZON_PROXIES = [p.strip().rstrip("/") for p in _RAW_PROXY.split(",") if p.strip()]
AMAZON_PROXY = AMAZON_PROXIES[0] if AMAZON_PROXIES else None

_proxy_lock = threading.Lock()
_proxy_idx = 0


def next_amazon_proxy():
    """Return the next proxy URL in round-robin order (None when no proxy is set)."""
    global _proxy_idx
    if not AMAZON_PROXIES:
        return None
    if len(AMAZON_PROXIES) == 1:
        return AMAZON_PROXIES[0]
    with _proxy_lock:
        proxy = AMAZON_PROXIES[_proxy_idx % len(AMAZON_PROXIES)]
        _proxy_idx += 1
        return proxy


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

