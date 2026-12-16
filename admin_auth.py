"""Admin authentication & live runtime settings stored in shared SQLite (kv_state).

Allows logging in from `/docs#settings` to add/remove WORKER_NODES, add/remove
AMAZON_PROXY entries, and tune cooldown/check intervals with instant hot-reload
across all cPanel Passenger worker processes (no cPanel restart needed).
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

import cache

COOKIE_NAME = "amz_admin_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 days
PBKDF2_ITERS = 120_000


def _b64e(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text):
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _get_signing_secret():
    """Return a persistent 32-byte HMAC secret shared across all processes via SQLite."""
    env_sec = (os.environ.get("ADMIN_SECRET") or "").strip()
    if env_sec:
        return env_sec.encode("utf-8")
    sec = cache.kv_get("admin_secret")
    if not sec or not isinstance(sec, str):
        sec = secrets.token_hex(32)
        cache.kv_set("admin_secret", sec)
    return sec.encode("utf-8")


def _hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return salt.hex(), dk.hex()


def _stored_auth():
    data = cache.kv_get("admin_auth")
    return data if isinstance(data, dict) and data.get("hash") and data.get("salt") else None


def _env_credentials():
    pwd = (os.environ.get("ADMIN_PASSWORD") or "").strip()
    if not pwd:
        return None
    user = (os.environ.get("ADMIN_USERNAME") or "admin").strip() or "admin"
    return user, pwd


def needs_setup():
    """True when neither SQLite admin_auth nor ADMIN_PASSWORD env var is configured."""
    return _stored_auth() is None and _env_credentials() is None


def setup_admin(username, password):
    """First-time admin account creation (only allowed when needs_setup() is True)."""
    if not needs_setup():
        return False, "Admin account is already configured."
    username = (username or "admin").strip()
    if len(username) < 2 or len(username) > 64:
        return False, "Username must be 2-64 characters."
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters."
    salt_hex, hash_hex = _hash_password(password)
    cache.kv_set("admin_auth", {
        "username": username,
        "salt": salt_hex,
        "hash": hash_hex,
        "updated_at": time.time(),
    })
    return True, None


def verify_credentials(username, password):
    """Verify username & password against SQLite hash (priority) or ADMIN_PASSWORD env."""
    username = (username or "").strip()
    password = password or ""
    if not username or not password:
        return False
    stored = _stored_auth()
    if stored:
        if not hmac.compare_digest(username.lower(), str(stored.get("username", "admin")).lower()):
            return False
        _, calc = _hash_password(password, stored["salt"])
        return hmac.compare_digest(calc, stored["hash"])
    env_creds = _env_credentials()
    if env_creds:
        env_u, env_p = env_creds
        return hmac.compare_digest(username.lower(), env_u.lower()) and hmac.compare_digest(password, env_p)
    return False


def change_password(current_password, new_password, new_username=None):
    """Update admin password (and optionally username) in SQLite."""
    stored = _stored_auth()
    cur_user = (stored or {}).get("username") or (os.environ.get("ADMIN_USERNAME") or "admin").strip()
    if not verify_credentials(cur_user, current_password):
        return False, "Current password is incorrect."
    if not new_password or len(new_password) < 6:
        return False, "New password must be at least 6 characters."
    uname = (new_username or cur_user).strip()
    if len(uname) < 2 or len(uname) > 64:
        return False, "Username must be 2-64 characters."
    salt_hex, hash_hex = _hash_password(new_password)
    cache.kv_set("admin_auth", {
        "username": uname,
        "salt": salt_hex,
        "hash": hash_hex,
        "updated_at": time.time(),
    })
    return True, None


def create_session_token(username):
    payload = json.dumps(
        {"u": username, "exp": int(time.time()) + SESSION_TTL_SECONDS},
        separators=(",", ":"),
    ).encode("utf-8")
    p_b64 = _b64e(payload)
    sig = hmac.new(_get_signing_secret(), p_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{p_b64}.{_b64e(sig)}"


def verify_session_token(token):
    """Return username string if token is valid and not expired, else None."""
    if not token or "." not in token:
        return None
    try:
        p_b64, s_b64 = token.split(".", 1)
        expected = hmac.new(_get_signing_secret(), p_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64e(expected), s_b64):
            return None
        data = json.loads(_b64d(p_b64).decode("utf-8"))
        if int(data.get("exp") or 0) < int(time.time()):
            return None
        return data.get("u") or "admin"
    except Exception:
        return None


def mask_proxy_url(url):
    """Mask password inside a proxy URL for safe UI display (never expose raw secrets)."""
    if not url:
        return ""
    if "://" in url:
        scheme, rest = url.split("://", 1)
    else:
        scheme, rest = "http", url
    if "@" in rest:
        auth, host = rest.rsplit("@", 1)
        if ":" in auth:
            user = auth.split(":", 1)[0]
            return f"{scheme}://{user}:****@{host}"
        return f"{scheme}://****@{host}"
    return f"{scheme}://{rest}"


def get_runtime_settings():
    """Return raw runtime overrides dict from SQLite (or None if using env defaults)."""
    saved = cache.kv_get("runtime_settings")
    return saved if isinstance(saved, dict) else None


def save_runtime_settings(updates):
    """Validate and persist runtime overrides to SQLite so all processes hot-reload."""
    cur = get_runtime_settings() or {}
    merged = dict(cur)

    if "worker_nodes" in updates:
        nodes = []
        for raw in updates["worker_nodes"] or []:
            u = str(raw).strip().rstrip("/")
            if u and u.startswith(("http://", "https://")) and u not in nodes:
                nodes.append(u)
        merged["worker_nodes"] = nodes

    if "disabled_nodes" in updates:
        dnodes = []
        for raw in updates["disabled_nodes"] or []:
            u = str(raw).strip().rstrip("/")
            if u and u.startswith(("http://", "https://")) and u not in dnodes:
                dnodes.append(u)
        merged["disabled_nodes"] = dnodes

    if "amazon_proxies" in updates:
        proxies = []
        for raw in updates["amazon_proxies"] or []:
            p = str(raw).strip().rstrip("/")
            if p and p not in proxies:
                proxies.append(p)
        merged["amazon_proxies"] = proxies

    if "disabled_proxies" in updates:
        dproxies = []
        for raw in updates["disabled_proxies"] or []:
            p = str(raw).strip().rstrip("/")
            if p and p not in dproxies:
                dproxies.append(p)
        merged["disabled_proxies"] = dproxies

    if "node_names" in updates and isinstance(updates["node_names"], dict):
        merged["node_names"] = {
            str(k).strip().rstrip("/"): str(v).strip()[:60]
            for k, v in updates["node_names"].items()
            if str(k).strip() and str(v).strip()
        }

    if "proxy_names" in updates and isinstance(updates["proxy_names"], dict):
        merged["proxy_names"] = {
            str(k).strip().rstrip("/"): str(v).strip()[:60]
            for k, v in updates["proxy_names"].items()
            if str(k).strip() and str(v).strip()
        }

    for key, lo, hi in (
        ("local_cooldown_seconds", 30, 86400),
        ("worker_cooldown_seconds", 30, 86400),
        ("proxy_cooldown_seconds", 30, 86400),
        ("amazon_check_interval", 60, 86400),
        ("worker_health_timeout", 2, 30),
    ):
        if key in updates and updates[key] is not None and str(updates[key]).strip() != "":
            val = float(updates[key])
            merged[key] = max(lo, min(hi, val))

    if "amazon_check_asin" in updates and updates["amazon_check_asin"]:
        asin = str(updates["amazon_check_asin"]).strip().upper()
        if len(asin) == 10 and asin.isalnum():
            merged["amazon_check_asin"] = asin

    if "worker_fallback_local" in updates:
        v = updates["worker_fallback_local"]
        merged["worker_fallback_local"] = v if isinstance(v, bool) else str(v).strip().lower() not in ("0", "false", "no", "off")

    merged["version"] = time.time()
    cache.kv_set("runtime_settings", merged)
    return merged


def reset_runtime_settings():
    """Clear DB overrides so all processes revert to cPanel/OS environment variables."""
    cache.kv_set("runtime_settings", {"reset": True, "version": time.time()})
