"""The 21 Amazon endpoints. Every path is served with and without the
`/amazon` prefix, so code generated against the hosted API (paths like
/products/details) runs unchanged against this server.

Params are validated by the package's own marshmallow schemas
(amazon/schemas.py): ONE param per input — `product` takes an ASIN or a
product link, `seller` an id or a seller link, and so on — and a pasted
amazon.de / amazon.co.uk … link picks that marketplace by itself.
"""
from collections import deque
import json
import threading
import time
from urllib.parse import urlencode

from bottle import request, response, route

import admin_auth
import cache
from cache import DontCache
import config
import docs_ui
import worker_pool
from amazon import image_search, influencers, products, rankings, schemas, search, sellers
from schema_fields import load_query
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError

_SERVER_STARTED_AT = time.time()
_METRICS_LOCK = threading.Lock()
_REQ_METRICS = {"total": 0, "ok": 0, "error": 0}
_RECENT_REQUESTS = deque(maxlen=25)


def _load_req_metrics_locked():
    saved = cache.kv_get("req_metrics")
    if isinstance(saved, dict):
        if isinstance(saved.get("counts"), dict):
            _REQ_METRICS.update(saved["counts"])
        if isinstance(saved.get("recent"), list):
            _RECENT_REQUESTS.clear()
            for item in saved["recent"][:25]:
                _RECENT_REQUESTS.append(item)


def _safe_request_headers():
    out = {}
    try:
        for k, v in request.headers.items():
            kl = str(k).lower()
            if kl in ("cookie", "authorization", "proxy-authorization"):
                out[k] = "[redacted]"
            else:
                out[k] = str(v)
    except Exception:
        pass
    return out


def _safe_response_headers():
    out = {}
    try:
        for k, v in response.headers.items():
            if str(k).lower() == "set-cookie":
                out[k] = "[redacted]"
            else:
                out[k] = str(v)
    except Exception:
        pass
    return out


def _client_ip():
    try:
        return (
            request.get_header("CF-Connecting-IP")
            or (request.get_header("X-Forwarded-For") or "").split(",")[0].strip()
            or request.environ.get("REMOTE_ADDR")
            or ""
        )
    except Exception:
        return ""


def _record_request(path, status_code, latency_ms, cache_state, served_by, response_body=""):
    log_id = None
    try:
        log_id = cache.log_request(
            method=request.method,
            path=path,
            query_string=request.query_string or "",
            full_url=request.url or path,
            status=status_code,
            cache_state=cache_state,
            served_by=served_by,
            latency_ms=latency_ms,
            client_ip=_client_ip(),
            request_headers=_safe_request_headers(),
            query_params=query_dict(),
            response_headers=_safe_response_headers(),
            response_body=response_body or "",
        )
    except Exception:
        log_id = None
    with _METRICS_LOCK:
        _load_req_metrics_locked()
        _REQ_METRICS["total"] += 1
        if 200 <= status_code < 400:
            _REQ_METRICS["ok"] += 1
        else:
            _REQ_METRICS["error"] += 1
        _RECENT_REQUESTS.appendleft({
            "id": log_id,
            "time": time.strftime("%H:%M:%S", time.localtime()),
            "path": path,
            "query_string": (request.query_string or "")[:120],
            "status": status_code,
            "latency_ms": round(latency_ms),
            "cache": cache_state,
            "served_by": served_by,
        })
        cache.kv_set("req_metrics", {"counts": dict(_REQ_METRICS), "recent": list(_RECENT_REQUESTS)})


def json_response(data, status=200):
    response.status = status
    response.content_type = "application/json"
    return json.dumps(data, ensure_ascii=False)


def query_dict():
    """The query as unicode strings (bottle 0.12's .get() hands back latin-1
    decoded bytes, so a UTF-8 "Café" would arrive as "CafÃ©")."""
    return {key: request.query.getunicode(key) for key in request.query.keys()}


def _page_link(path, params, page):
    if not page:
        return None
    query = {k: v for k, v in params.items() if v not in (None, "")}
    query["page"] = page
    return f"{request.urlparts.scheme}://{request.urlparts.netloc}{path}?{urlencode(query)}"


def paginate(result, path, params):
    """Lift the endpoint's `pagination` block into the flat shape the hosted
    API returns: count / per_page / current_page / total_pages / next / previous."""
    pagination = result.pop("pagination", None) or {}
    page = int(pagination.get("page") or params.get("page") or 1)
    total_pages = int(pagination.get("total_pages") or 0)
    out = {
        "count": pagination.get("total_count"),
        "per_page": pagination.get("items_per_page"),
        "current_page": page,
        "total_pages": total_pages,
        "next": _page_link(path, params, page + 1 if page < total_pages else None),
        "previous": _page_link(path, params, page - 1 if page > 1 else None),
    }
    out.update(result)
    return out


def handle(schema, impl, paginated):
    """Validate -> cache lookup -> call -> cache store -> map errors:
    bad params 400, missing entity 404, Amazon blocks / transport failures 502,
    anything else 500. Pass ?fresh=true on any route to bypass cache."""
    req_t0 = time.perf_counter()
    raw = query_dict()
    fresh_val = str(raw.pop("fresh", "") or "").strip().lower()
    bypass_cache = fresh_val in ("1", "true", "yes", "on")

    data, error = load_query(schema, raw)
    if error:
        err_body = json_response(error, 400)
        _record_request(request.path, 400, (time.perf_counter() - req_t0) * 1000, "BYPASS", "validation", err_body)
        return err_body

    cache_key = cache.make_key(request.path, data)
    ttl = cache.ttl_for(request.path)
    if not bypass_cache and ttl > 0:
        cached_body = cache.get(cache_key)
        if cached_body is not None:
            response.status = 200
            response.content_type = "application/json"
            response.set_header("X-Cache", "HIT")
            response.set_header("X-Served-By", "cache")
            _record_request(request.path, 200, (time.perf_counter() - req_t0) * 1000, "HIT", "cache", cached_body)
            return cached_body

    is_router_hop = bool(request.get_header(worker_pool.ROUTER_HOP_HEADER))
    can_route = worker_pool.enabled() and not is_router_hop

    def _run_local():
        import time as _time
        t0 = _time.perf_counter()
        try:
            cache.set_bypass(bypass_cache)
            result = impl(**data)
        except ValueError as e:
            return ("client_error", json_response({"error": str(e)}, 400))
        except BadRequest as e:
            return ("client_error", json_response({"error": f"amazon rejected the request: {e}"}, 400))
        except NotFound as e:
            return ("client_error", json_response({"error": str(e) or "not found"}, 404))
        except (Blocked, UpstreamError) as e:
            return ("blocked", str(e) or type(e).__name__, isinstance(e, Blocked))
        except Exception as e:
            return ("client_error", json_response({"error": f"{type(e).__name__}: {e}"}, 500))
        finally:
            cache.set_bypass(False)

        ms = round((_time.perf_counter() - t0) * 1000)
        store_in_cache = True
        if isinstance(result, DontCache):
            result = result.data
            store_in_cache = False
        if paginated:
            result = paginate(result, request.path, raw)
        body = json_response(result)

        if can_route and worker_pool.looks_all_blocked(200, body):
            return ("blocked_body", body)

        return ("ok", body, store_in_cache, ms)

    # Single-server mode or worker receiving forwarded hop -> run locally directly
    if not can_route:
        res = _run_local()
        if res[0] == "client_error":
            _record_request(request.path, response.status_code, (time.perf_counter() - req_t0) * 1000, "MISS", "local", res[1])
            return res[1]
        if res[0] == "blocked":
            _, err_msg, is_blk = res
            msg = f"amazon blocked the request, retry later: {err_msg}" if is_blk else f"amazon request failed: {err_msg}"
            err_body = json_response({"error": msg}, 502)
            _record_request(request.path, 502, (time.perf_counter() - req_t0) * 1000, "MISS", "local", err_body)
            return err_body
        _, body, store_in_cache, _ms = res
        served_label = config.describe_recent_egress(req_t0)
        response.set_header("X-Cache", "MISS")
        response.set_header("X-Served-By", served_label)
        if store_in_cache and ttl > 0:
            cache.set(cache_key, body, ttl)
        _record_request(request.path, 200, (time.perf_counter() - req_t0) * 1000, "MISS", served_label, body)
        return body

    # Multi-node fastest-healthy-first routing (skips offline & cooldown servers completely)
    order = worker_pool.best_route_order()
    last_error = "all servers are offline or in cooldown; retry later"
    for target in order:
        if target == "local":
            res = _run_local()
            if res[0] == "client_error":
                _record_request(request.path, response.status_code, (time.perf_counter() - req_t0) * 1000, "MISS", "local", res[1])
                return res[1]
            if res[0] == "blocked":
                _, err_msg, _is_blk = res
                worker_pool.mark_local_blocked(err_msg)
                last_error = err_msg
                continue
            if res[0] == "blocked_body":
                worker_pool.mark_local_blocked("Amazon block in bulk response")
                last_error = "Amazon block in bulk response"
                continue
            _, body, store_in_cache, ms = res
            worker_pool.mark_local_ok(ms)
            served_label = config.describe_recent_egress(req_t0)
            response.set_header("X-Cache", "MISS")
            response.set_header("X-Served-By", served_label)
            if store_in_cache and ttl > 0:
                cache.set(cache_key, body, ttl)
            _record_request(request.path, 200, (time.perf_counter() - req_t0) * 1000, "MISS", served_label, body)
            return body
        else:
            forwarded = worker_pool.forward_one(target, request.path, request.query_string)
            if forwarded is not None:
                f_status, f_body, served_by = forwarded
                response.status = f_status
                response.content_type = "application/json"
                response.set_header("X-Cache", "MISS")
                response.set_header("X-Served-By", served_by)
                if f_status == 200 and ttl > 0:
                    cache.set(cache_key, f_body, ttl)
                _record_request(request.path, f_status, (time.perf_counter() - req_t0) * 1000, "MISS", served_by, f_body)
                return f_body

    response.set_header("X-Served-By", "none")
    err_body = json_response({"error": last_error}, 502)
    _record_request(request.path, 502, (time.perf_counter() - req_t0) * 1000, "MISS", "none", err_body)
    return err_body


ENDPOINTS = [
    # path, schema, function, paginated
    ("/products/full", schemas.FullProductSchema, products.full_details, False),
    ("/products/price-stock", schemas.BulkSchema, products.price_stock, False),
    ("/products/details", schemas.ProductDetailsSchema, products.details, False),
    ("/search/autocomplete", schemas.AutocompleteSchema, search.autocomplete, False),
    ("/search", schemas.SearchSchema, search.search, True),
    ("/products/reviews", schemas.ProductSchema, products.reviews, False),
    ("/products/offers", schemas.OffersSchema, products.offers, True),
    ("/products/variations", schemas.ProductSchema, products.variations, False),
    ("/products/bulk", schemas.BulkSchema, products.bulk, False),
    ("/products/lookup", schemas.LookupSchema, search.lookup, False),
    ("/products/search-by-image", schemas.ImageSearchSchema, image_search.search_by_image, False),
    ("/best-sellers", schemas.BestsellersSchema, rankings.bestsellers, True),
    ("/best-sellers/categories", schemas.BestsellerCategoriesSchema, rankings.bestseller_categories, False),
    ("/deals", schemas.DealsSchema, rankings.deals, True),
    ("/categories", schemas.CategoriesSchema, search.categories, False),
    ("/categories/tree", schemas.CategoryTreeSchema, search.category_tree, False),
    ("/categories/products", schemas.CategoryProductsSchema, search.category_products, True),
    ("/sellers/details", schemas.SellerSchema, sellers.profile, False),
    ("/sellers/feedback", schemas.SellerFeedbackSchema, sellers.feedback, True),
    ("/sellers/products", schemas.SellerProductsSchema, sellers.products, True),
    ("/influencers/details", schemas.InfluencerSchema, influencers.profile, False),
    ("/influencers/posts", schemas.InfluencerPostsSchema, influencers.posts, False),
    ("/influencers/posts/products", schemas.InfluencerPostSchema, influencers.post_products, False),
    ("/scrape", schemas.ScrapeUrlSchema, products.scrape_url, False),
]


def mount(path, schema, impl, paginated):
    """Serve an endpoint at /path and /amazon/path."""
    def handler():
        return handle(schema, impl, paginated)
    handler.__name__ = "amazon_" + path.strip("/").replace("/", "_").replace("-", "_")
    route(path, method="GET")(handler)
    route("/amazon" + path, method="GET")(handler)


for _path, _schema, _impl, _paginated in ENDPOINTS:
    mount(_path, _schema, _impl, _paginated)


@route("/", method="GET")
@route("/health", method="GET")
def health():
    is_probe = bool(request.get_header(worker_pool.ROUTER_HOP_HEADER))
    return json_response({
        "status": "ok",
        "docs": "/docs",
        "workers": worker_pool.status(refresh=not is_probe),
        "endpoints": [e[0] for e in ENDPOINTS],
    })


def _probe_amazon_egress(asin, proxy_url=None, attempts=2):
    """Thread-safe live Amazon price-stock test using either Direct IP (proxy_url=None)
    or a specific proxy URL. Retries up to `attempts` times (fresh session / rotating IP
    each try) before returning failure so one slow/blocked rotating IP doesn't mark it down."""
    import time
    from curl_cffi import requests as curl_requests
    from amazon import fetch as amz_fetch, parsers as P, sites

    site = sites.site("US")
    last_res = {"ok": False, "latency_ms": 0, "error": "Unknown error"}
    for attempt in range(1, max(1, attempts) + 1):
        t0 = time.perf_counter()
        sess = curl_requests.Session(impersonate=site["fingerprint"], timeout=12, use_thread_local_curl=False)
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
                last_res = {"ok": False, "status": resp.status_code, "latency_ms": ms, "attempts": attempt, "error": f"Amazon blocked: {reason}"}
                continue
            if resp.status_code != 200:
                last_res = {"ok": False, "status": resp.status_code, "latency_ms": ms, "attempts": attempt, "error": f"HTTP {resp.status_code}"}
                continue
            parsed = P.offers_page(resp.text or "", site)
            offers_rows = parsed.get("offers") or []
            priced = [o for o in offers_rows if (o.get("price") or {}).get("amount") is not None]
            pinned = next((o for o in priced if o.get("is_pinned")), None)
            primary = pinned or (priced[0] if priced else None)
            return {
                "ok": True,
                "status": 200,
                "latency_ms": ms,
                "attempts": attempt,
                "asin": asin,
                "price": primary["price"]["amount"] if primary else None,
                "stock": "In Stock" if primary else "Out of Stock",
                "error": None,
            }
        except Exception as e:
            last_res = {
                "ok": False,
                "latency_ms": round((time.perf_counter() - t0) * 1000),
                "attempts": attempt,
                "error": f"{type(e).__name__}: {e}",
            }
        finally:
            try:
                sess.close()
            except Exception:
                pass
    return last_res


@route("/health/overview", method="GET")
def health_overview():
    """Real-time dashboard overview: uptime, request totals, cache stats,
    recent request log, and live worker/proxy health + speed rankings."""
    with _METRICS_LOCK:
        _load_req_metrics_locked()
        req_stats = dict(_REQ_METRICS)
        recent = list(_RECENT_REQUESTS)
    total = req_stats["total"]
    req_stats["success_rate_percent"] = round((req_stats["ok"] / total) * 100, 1) if total else 100.0
    return json_response({
        "status": "ok",
        "uptime_seconds": round(time.time() - _SERVER_STARTED_AT),
        "requests": req_stats,
        "cache": cache.stats(),
        "workers": worker_pool.status(refresh=True),
        "recent_requests": recent,
    })


@route("/health/check-all", method="GET")
def health_check_all():
    """Pre-check Amazon reachability + speed across cPanel (local) and all worker nodes.
    Call via cPanel Cron every 15 min (or click 'Run Full Amazon Check' in /docs)
    to keep speed rankings fresh and put blocked servers in cooldown proactively."""
    asin = (query_dict().get("product") or "").strip().upper() or None
    return json_response(worker_pool.check_all_amazon(asin=asin))


@route("/health/test-node", method="GET")
def test_node():
    """Live diagnostic: test Amazon directly via `direct` (cPanel Direct IP),
    `proxy:<idx>` (specific configured proxy), or a configured worker node URL."""
    import time
    import config

    raw = query_dict()
    target = (raw.get("target") or "direct").strip().rstrip("/")
    asin = (raw.get("product") or "B07QSFHT27").strip().upper()
    t0 = time.perf_counter()

    if target in ("direct", "local"):
        res = _probe_amazon_egress(asin, proxy_url=None)
        if res.get("ok"):
            worker_pool.mark_local_ok(res.get("latency_ms"))
        else:
            worker_pool.mark_local_blocked(res.get("error") or "Direct IP blocked")
        return json_response({"target": "direct", **res})

    if target.startswith("proxy:"):
        try:
            idx = int(target.split(":", 1)[1])
            proxy_url = config.AMAZON_PROXIES[idx]
        except Exception:
            return json_response({"target": target, "ok": False, "error": "Invalid proxy index"}, 400)
        res = _probe_amazon_egress(asin, proxy_url=proxy_url)
        if res.get("ok"):
            config.mark_proxy_ok(proxy_url, res.get("latency_ms"))
        elif "Amazon blocked" in str(res.get("error") or ""):
            config.mark_proxy_blocked(proxy_url, res.get("error"))
        else:
            config.mark_proxy_offline(proxy_url, res.get("error") or "Connection failed")
        return json_response({"target": target, **res})

    if target not in worker_pool.NODES:
        return json_response({"target": target, "ok": False, "error": "Unknown node URL (not in WORKER_NODES)"}, 400)

    last_res = {"target": target, "ok": False, "latency_ms": 0, "attempts": 2, "error": "Unknown error"}
    last_offline = True
    for attempt in range(1, 3):
        t_try = time.perf_counter()
        try:
            resp = worker_pool._http_session().get(
                f"{target}/products/price-stock?products={asin}&country=US&fresh=true",
                headers={worker_pool.ROUTER_HOP_HEADER: "1", "Accept": "application/json"},
                timeout=18,
            )
            ms = round((time.perf_counter() - t_try) * 1000)
            if resp.status_code != 200:
                last_offline = resp.status_code in worker_pool._OFFLINE_HTTP_CODES
                last_res = {"target": target, "ok": False, "status": resp.status_code, "latency_ms": ms, "attempts": attempt, "error": f"HTTP {resp.status_code}"}
                continue
            data = json.loads(resp.text or "{}")
            item = (data.get("products") or [{}])[0]
            err = item.get("error")
            if err:
                last_offline = False
                last_res = {
                    "target": target, "ok": False, "status": 200, "latency_ms": ms,
                    "attempts": attempt, "asin": asin, "price": None, "stock": item.get("stock_status"), "error": err,
                }
                continue
            worker_pool._mark_ok(target, ms)
            return json_response({
                "target": target,
                "ok": True,
                "status": 200,
                "latency_ms": ms,
                "attempts": attempt,
                "asin": asin,
                "price": (item.get("price") or {}).get("amount"),
                "stock": item.get("stock_status"),
                "error": None,
            })
        except Exception as e:
            last_offline = True
            last_res = {
                "target": target,
                "ok": False,
                "latency_ms": round((time.perf_counter() - t_try) * 1000),
                "attempts": attempt,
                "error": f"{type(e).__name__}: {e}",
            }

    if last_offline:
        worker_pool._mark_offline(target, last_res.get("error") or "Offline")
    else:
        worker_pool._mark_blocked(target, last_res.get("error") or "Blocked")
    return json_response(last_res)


def _admin_user():
    tok = request.get_cookie(admin_auth.COOKIE_NAME)
    return admin_auth.verify_session_token(tok)


def _set_admin_cookie(username):
    tok = admin_auth.create_session_token(username)
    is_https = request.url.startswith("https://") or (request.get_header("X-Forwarded-Proto") or "").lower() == "https"
    response.set_cookie(
        admin_auth.COOKIE_NAME,
        tok,
        path="/",
        max_age=admin_auth.SESSION_TTL_SECONDS,
        httponly=True,
        secure=is_https,
        samesite="Lax",
    )


def _json_body():
    try:
        data = request.json
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    try:
        raw = request.body.read().decode("utf-8", "ignore")
        parsed = json.loads(raw) if raw else {}
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _disabled_lists():
    rt = admin_auth.get_runtime_settings() or {}
    if rt.get("reset"):
        return [], []
    d_nodes = [str(u).strip().rstrip("/") for u in (rt.get("disabled_nodes") or []) if str(u).strip()]
    d_proxies = [str(p).strip().rstrip("/") for p in (rt.get("disabled_proxies") or []) if str(p).strip()]
    return d_nodes, d_proxies


def _name_maps():
    rt = admin_auth.get_runtime_settings() or {}
    if rt.get("reset"):
        return {}, {}
    n_names = dict(rt.get("node_names") or {}) if isinstance(rt.get("node_names"), dict) else {}
    p_names = dict(rt.get("proxy_names") or {}) if isinstance(rt.get("proxy_names"), dict) else {}
    return n_names, p_names


def _current_settings_payload():
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    nodes_items = [{"url": u, "name": n_names.get(u) or "", "enabled": True} for u in worker_pool.NODES] + [
        {"url": u, "name": n_names.get(u) or "", "enabled": False} for u in d_nodes if u not in worker_pool.NODES
    ]
    proxies = [
        {"index": i, "name": p_names.get(p) or "", "masked": admin_auth.mask_proxy_url(p), "id": f"proxy:{i}", "enabled": True}
        for i, p in enumerate(config.AMAZON_PROXIES)
    ] + [
        {"index": i, "name": p_names.get(p) or "", "masked": admin_auth.mask_proxy_url(p), "id": f"disabled_proxy:{i}", "enabled": False}
        for i, p in enumerate(d_proxies)
    ]
    return {
        "worker_nodes": list(worker_pool.NODES),
        "nodes_items": nodes_items,
        "proxies": proxies,
        "local_cooldown_seconds": int(worker_pool.LOCAL_COOLDOWN_SECONDS),
        "worker_cooldown_seconds": int(worker_pool.WORKER_COOLDOWN_SECONDS),
        "proxy_cooldown_seconds": int(config.PROXY_COOLDOWN_SECONDS),
        "amazon_check_interval": int(worker_pool.AMAZON_CHECK_INTERVAL),
        "worker_health_timeout": int(worker_pool.HEALTH_TIMEOUT),
        "amazon_check_asin": worker_pool.AMAZON_CHECK_ASIN,
        "worker_fallback_local": bool(worker_pool.FALLBACK_LOCAL),
        "has_db_overrides": bool(admin_auth.get_runtime_settings() and not (admin_auth.get_runtime_settings() or {}).get("reset")),
    }


@route("/admin/auth/status", method="GET")
def admin_auth_status():
    user = _admin_user()
    return json_response({
        "authenticated": bool(user),
        "needs_setup": admin_auth.needs_setup(),
        "username": user,
    })


@route("/admin/auth/setup", method="POST")
def admin_auth_setup():
    body = _json_body()
    username = (body.get("username") or "admin").strip()
    password = body.get("password") or ""
    ok, err = admin_auth.setup_admin(username, password)
    if not ok:
        return json_response({"ok": False, "error": err}, 400)
    _set_admin_cookie(username)
    return json_response({"ok": True, "username": username})


@route("/admin/auth/login", method="POST")
def admin_auth_login():
    if admin_auth.needs_setup():
        return json_response({"ok": False, "error": "Please complete first-time admin setup first.", "needs_setup": True}, 400)
    body = _json_body()
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    if not admin_auth.verify_credentials(username, password):
        return json_response({"ok": False, "error": "Invalid username or password."}, 401)
    _set_admin_cookie(username)
    return json_response({"ok": True, "username": username})


@route("/admin/auth/logout", method="POST")
def admin_auth_logout():
    response.delete_cookie(admin_auth.COOKIE_NAME, path="/")
    return json_response({"ok": True})


@route("/admin/auth/password", method="POST")
def admin_auth_password():
    user = _admin_user()
    if not user:
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    ok, err = admin_auth.change_password(
        body.get("current_password") or "",
        body.get("new_password") or "",
        body.get("new_username") or None,
    )
    if not ok:
        return json_response({"ok": False, "error": err}, 400)
    new_u = (body.get("new_username") or user).strip() or user
    _set_admin_cookie(new_u)
    return json_response({"ok": True, "username": new_u})


@route("/admin/settings", method="GET")
def admin_get_settings():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/settings", method="POST")
def admin_update_settings():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    # Preserve existing nodes & proxies unless explicitly supplied
    payload = dict(body)
    if "worker_nodes" not in payload:
        payload["worker_nodes"] = list(worker_pool.NODES)
    if "amazon_proxies" not in payload:
        payload["amazon_proxies"] = list(config.AMAZON_PROXIES)
    admin_auth.save_runtime_settings(payload)
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/nodes/add", method="POST")
def admin_add_node():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    url = str(body.get("url") or "").strip().rstrip("/")
    name = str(body.get("name") or "").strip()[:60]
    if not url.startswith(("http://", "https://")):
        return json_response({"ok": False, "error": "Node URL must start with http:// or https://"}, 400)
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    nodes = list(worker_pool.NODES)
    if url not in nodes:
        nodes.append(url)
    if name:
        n_names[url] = name
    admin_auth.save_runtime_settings({
        "worker_nodes": nodes,
        "disabled_nodes": d_nodes,
        "amazon_proxies": list(config.AMAZON_PROXIES),
        "disabled_proxies": d_proxies,
        "node_names": n_names,
        "proxy_names": p_names,
    })
    worker_pool.reload_runtime_settings()
    threading.Thread(target=worker_pool._probe_one, args=(url,), daemon=True).start()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/nodes/remove", method="POST")
def admin_remove_node():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    url = str(_json_body().get("url") or "").strip().rstrip("/")
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    nodes = [u for u in worker_pool.NODES if u != url]
    d_nodes = [u for u in d_nodes if u != url]
    n_names.pop(url, None)
    admin_auth.save_runtime_settings({
        "worker_nodes": nodes,
        "disabled_nodes": d_nodes,
        "amazon_proxies": list(config.AMAZON_PROXIES),
        "disabled_proxies": d_proxies,
        "node_names": n_names,
        "proxy_names": p_names,
    })
    worker_pool.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/nodes/toggle", method="POST")
def admin_toggle_node():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    url = str(_json_body().get("url") or "").strip().rstrip("/")
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    nodes = list(worker_pool.NODES)
    if url in nodes:
        nodes = [u for u in nodes if u != url]
        if url not in d_nodes:
            d_nodes.append(url)
        enabled_now = False
    elif url in d_nodes:
        d_nodes = [u for u in d_nodes if u != url]
        if url not in nodes:
            nodes.append(url)
        enabled_now = True
    else:
        return json_response({"ok": False, "error": "Worker node not found"}, 404)
    admin_auth.save_runtime_settings({
        "worker_nodes": nodes,
        "disabled_nodes": d_nodes,
        "amazon_proxies": list(config.AMAZON_PROXIES),
        "disabled_proxies": d_proxies,
    })
    worker_pool.reload_runtime_settings()
    if enabled_now:
        threading.Thread(target=worker_pool._probe_one, args=(url,), daemon=True).start()
    return json_response({"ok": True, "enabled": enabled_now, "settings": _current_settings_payload()})


@route("/admin/nodes/edit", method="POST")
def admin_edit_node():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    old_url = str(body.get("old_url") or "").strip().rstrip("/")
    new_url = str(body.get("new_url") or old_url).strip().rstrip("/")
    new_name = body.get("name")
    if not new_url.startswith(("http://", "https://")):
        return json_response({"ok": False, "error": "Node URL must start with http:// or https://"}, 400)
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    nodes = list(worker_pool.NODES)
    replaced_active = False
    if old_url in nodes:
        nodes = [new_url if u == old_url else u for u in nodes]
        replaced_active = True
    elif old_url in d_nodes:
        d_nodes = [new_url if u == old_url else u for u in d_nodes]
    else:
        return json_response({"ok": False, "error": "Original node URL not found"}, 404)
    old_name = n_names.pop(old_url, "")
    final_name = (str(new_name).strip()[:60] if new_name is not None else old_name)
    if final_name:
        n_names[new_url] = final_name
    admin_auth.save_runtime_settings({
        "worker_nodes": nodes,
        "disabled_nodes": d_nodes,
        "amazon_proxies": list(config.AMAZON_PROXIES),
        "disabled_proxies": d_proxies,
        "node_names": n_names,
        "proxy_names": p_names,
    })
    worker_pool.reload_runtime_settings()
    if replaced_active and new_url != old_url:
        threading.Thread(target=worker_pool._probe_one, args=(new_url,), daemon=True).start()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/proxies/add", method="POST")
def admin_add_proxy():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    proxy_url = str(body.get("url") or "").strip().rstrip("/")
    name = str(body.get("name") or "").strip()[:60]
    if not proxy_url or "://" not in proxy_url:
        return json_response({"ok": False, "error": "Proxy URL must include scheme, e.g. http://user:pass@host:port"}, 400)
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    proxies = list(config.AMAZON_PROXIES)
    if proxy_url not in proxies:
        proxies.append(proxy_url)
    if name:
        p_names[proxy_url] = name
    admin_auth.save_runtime_settings({
        "worker_nodes": list(worker_pool.NODES),
        "disabled_nodes": d_nodes,
        "amazon_proxies": proxies,
        "disabled_proxies": d_proxies,
        "node_names": n_names,
        "proxy_names": p_names,
    })
    config.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/proxies/remove", method="POST")
def admin_remove_proxy():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    try:
        idx = int(body.get("index"))
    except Exception:
        return json_response({"ok": False, "error": "Valid proxy index is required"}, 400)
    is_enabled = body.get("enabled", True) is not False
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    proxies = list(config.AMAZON_PROXIES)
    target_list = proxies if is_enabled else d_proxies
    if idx < 0 or idx >= len(target_list):
        return json_response({"ok": False, "error": "Proxy index out of range"}, 400)
    removed = target_list.pop(idx)
    p_names.pop(removed, None)
    admin_auth.save_runtime_settings({
        "worker_nodes": list(worker_pool.NODES),
        "disabled_nodes": d_nodes,
        "amazon_proxies": proxies,
        "disabled_proxies": d_proxies,
        "node_names": n_names,
        "proxy_names": p_names,
    })
    config.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/proxies/toggle", method="POST")
def admin_toggle_proxy():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    try:
        idx = int(body.get("index"))
    except Exception:
        return json_response({"ok": False, "error": "Valid proxy index is required"}, 400)
    is_enabled = body.get("enabled", True) is not False
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    proxies = list(config.AMAZON_PROXIES)
    if is_enabled:
        if idx < 0 or idx >= len(proxies):
            return json_response({"ok": False, "error": "Proxy index out of range"}, 400)
        p = proxies.pop(idx)
        if p not in d_proxies:
            d_proxies.append(p)
        enabled_now = False
    else:
        if idx < 0 or idx >= len(d_proxies):
            return json_response({"ok": False, "error": "Proxy index out of range"}, 400)
        p = d_proxies.pop(idx)
        if p not in proxies:
            proxies.append(p)
        enabled_now = True
    admin_auth.save_runtime_settings({
        "worker_nodes": list(worker_pool.NODES),
        "disabled_nodes": d_nodes,
        "amazon_proxies": proxies,
        "disabled_proxies": d_proxies,
    })
    config.reload_runtime_settings()
    return json_response({"ok": True, "enabled": enabled_now, "settings": _current_settings_payload()})


@route("/admin/proxies/edit", method="POST")
def admin_edit_proxy():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    try:
        idx = int(body.get("index"))
    except Exception:
        return json_response({"ok": False, "error": "Valid proxy index is required"}, 400)
    is_enabled = body.get("enabled", True) is not False
    new_url_raw = str(body.get("new_url") or "").strip().rstrip("/")
    new_name = body.get("name")
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    proxies = list(config.AMAZON_PROXIES)
    target_list = proxies if is_enabled else d_proxies
    if idx < 0 or idx >= len(target_list):
        return json_response({"ok": False, "error": "Proxy index out of range"}, 400)
    old_url = target_list[idx]
    final_url = old_url
    if new_url_raw:
        if "://" not in new_url_raw:
            return json_response({"ok": False, "error": "Proxy URL must include scheme, e.g. http://user:pass@host:port"}, 400)
        target_list[idx] = new_url_raw
        final_url = new_url_raw
    old_name = p_names.pop(old_url, "")
    final_name = (str(new_name).strip()[:60] if new_name is not None else old_name)
    if final_name:
        p_names[final_url] = final_name
    admin_auth.save_runtime_settings({
        "worker_nodes": list(worker_pool.NODES),
        "disabled_nodes": d_nodes,
        "amazon_proxies": proxies,
        "disabled_proxies": d_proxies,
        "node_names": n_names,
        "proxy_names": p_names,
    })
    config.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/settings/reset", method="POST")
def admin_reset_settings():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    admin_auth.reset_runtime_settings()
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/admin/settings/export", method="GET")
def admin_export_settings():
    """Export full live config (nodes, proxies, names, disabled lists, env settings) as JSON."""
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    d_nodes, d_proxies = _disabled_lists()
    n_names, p_names = _name_maps()
    return json_response({
        "ok": True,
        "backup": {
            "format": "amazon-scraper-settings-v1",
            "exported_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "worker_nodes": list(worker_pool.NODES),
            "disabled_nodes": d_nodes,
            "node_names": n_names,
            "amazon_proxies": list(config.AMAZON_PROXIES),
            "disabled_proxies": d_proxies,
            "proxy_names": p_names,
            "local_cooldown_seconds": int(worker_pool.LOCAL_COOLDOWN_SECONDS),
            "worker_cooldown_seconds": int(worker_pool.WORKER_COOLDOWN_SECONDS),
            "proxy_cooldown_seconds": int(config.PROXY_COOLDOWN_SECONDS),
            "amazon_check_interval": int(worker_pool.AMAZON_CHECK_INTERVAL),
            "worker_health_timeout": int(worker_pool.HEALTH_TIMEOUT),
            "amazon_check_asin": worker_pool.AMAZON_CHECK_ASIN,
            "worker_fallback_local": bool(worker_pool.FALLBACK_LOCAL),
        },
    })


@route("/admin/settings/import", method="POST")
def admin_import_settings():
    """Import a previously exported JSON backup and apply live across all processes."""
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    body = _json_body()
    backup = body.get("backup") if isinstance(body.get("backup"), dict) else body
    if not isinstance(backup, dict):
        return json_response({"ok": False, "error": "Invalid JSON backup object."}, 400)
    allowed_keys = (
        "worker_nodes", "disabled_nodes", "node_names",
        "amazon_proxies", "disabled_proxies", "proxy_names",
        "local_cooldown_seconds", "worker_cooldown_seconds", "proxy_cooldown_seconds",
        "amazon_check_interval", "worker_health_timeout", "amazon_check_asin", "worker_fallback_local",
    )
    payload = {k: backup[k] for k in allowed_keys if k in backup}
    if not payload:
        return json_response({"ok": False, "error": "No valid settings fields found in imported JSON."}, 400)
    admin_auth.save_runtime_settings(payload)
    worker_pool.reload_runtime_settings()
    config.reload_runtime_settings()
    return json_response({"ok": True, "settings": _current_settings_payload()})


@route("/health/logs", method="GET")
def health_logs():
    """Paginated API request logs stored in SQLite (newest first)."""
    raw = query_dict()
    try:
        page = int(raw.get("page") or 1)
    except Exception:
        page = 1
    try:
        per_page = int(raw.get("per_page") or 25)
    except Exception:
        per_page = 25
    q = (raw.get("q") or "").strip() or None
    st = (raw.get("status") or "").strip().lower() or None
    ch = (raw.get("cache") or "").strip().upper() or None
    return json_response(cache.list_request_logs(page=page, per_page=per_page, q=q, status_filter=st, cache_filter=ch))


@route("/health/logs/<log_id:int>", method="GET")
def health_log_detail(log_id):
    """Full request & response details (headers, query params, response body) for one log entry."""
    item = cache.get_request_log(log_id)
    if not item:
        return json_response({"error": "Log entry not found"}, 404)
    return json_response(item)


@route("/admin/logs/clear", method="POST")
def admin_clear_logs():
    if not _admin_user():
        return json_response({"ok": False, "error": "Unauthorized"}, 401)
    cache.clear_request_logs()
    return json_response({"ok": True})


@route("/docs", method="GET")
@route("/docs/", method="GET")
def docs_page():
    response.content_type = "text/html; charset=utf-8"
    return docs_ui.DOCS_HTML


@route("/docs/spec.json", method="GET")
def docs_spec():
    return json_response(docs_ui.build_spec(ENDPOINTS))
