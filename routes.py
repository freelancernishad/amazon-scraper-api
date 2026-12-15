"""The 21 Amazon endpoints. Every path is served with and without the
`/amazon` prefix, so code generated against the hosted API (paths like
/products/details) runs unchanged against this server.

Params are validated by the package's own marshmallow schemas
(amazon/schemas.py): ONE param per input — `product` takes an ASIN or a
product link, `seller` an id or a seller link, and so on — and a pasted
amazon.de / amazon.co.uk … link picks that marketplace by itself.
"""
import json
from urllib.parse import urlencode

from bottle import request, response, route

import cache
from cache import DontCache
import docs_ui
import worker_pool
from amazon import image_search, influencers, products, rankings, schemas, search, sellers
from schema_fields import load_query
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError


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
    raw = query_dict()
    fresh_val = str(raw.pop("fresh", "") or "").strip().lower()
    bypass_cache = fresh_val in ("1", "true", "yes", "on")

    data, error = load_query(schema, raw)
    if error:
        return json_response(error, 400)

    cache_key = cache.make_key(request.path, data)
    ttl = cache.ttl_for(request.path)
    if not bypass_cache and ttl > 0:
        cached_body = cache.get(cache_key)
        if cached_body is not None:
            response.status = 200
            response.content_type = "application/json"
            response.set_header("X-Cache", "HIT")
            response.set_header("X-Served-By", "cache")
            return cached_body

    is_router_hop = bool(request.get_header(worker_pool.ROUTER_HOP_HEADER))
    can_route = worker_pool.enabled() and not is_router_hop

    def _try_workers():
        forwarded = worker_pool.forward(request.path, request.query_string)
        if forwarded is None:
            return None
        f_status, f_body, served_by = forwarded
        response.status = f_status
        response.content_type = "application/json"
        response.set_header("X-Cache", "MISS")
        response.set_header("X-Served-By", served_by)
        if f_status == 200 and ttl > 0:
            cache.set(cache_key, f_body, ttl)
        return f_body

    # If cPanel (local) is in 30-min cooldown, skip cPanel completely and hit workers directly
    if can_route and not worker_pool.local_is_healthy():
        w_body = _try_workers()
        if w_body is not None:
            return w_body
        response.set_header("X-Served-By", "none")
        return json_response({"error": "cPanel is in cooldown and all worker nodes are offline or in cooldown; retry later"}, 502)

    try:
        cache.set_bypass(bypass_cache)
        result = impl(**data)
    except ValueError as e:
        return json_response({"error": str(e)}, 400)
    except BadRequest as e:
        return json_response({"error": f"amazon rejected the request: {e}"}, 400)
    except NotFound as e:
        return json_response({"error": str(e) or "not found"}, 404)
    except (Blocked, UpstreamError) as e:
        if can_route:
            worker_pool.mark_local_blocked(str(e) or type(e).__name__)
            w_body = _try_workers()
            if w_body is not None:
                return w_body
        msg = f"amazon blocked the request, retry later: {e}" if isinstance(e, Blocked) else f"amazon request failed: {e}"
        return json_response({"error": msg}, 502)
    except Exception as e:
        return json_response({"error": f"{type(e).__name__}: {e}"}, 500)
    finally:
        cache.set_bypass(False)

    store_in_cache = True
    if isinstance(result, DontCache):       # an answer not worth caching
        result = result.data
        store_in_cache = False
    if paginated:
        result = paginate(result, request.path, raw)
    body = json_response(result)

    # Detect bulk/price-stock 200 responses where every item got an Amazon block
    if can_route and worker_pool.looks_all_blocked(200, body):
        worker_pool.mark_local_blocked("Amazon block in bulk response")
        w_body = _try_workers()
        if w_body is not None:
            return w_body
        response.set_header("X-Cache", "MISS")
        response.set_header("X-Served-By", "local")
        return body

    if can_route:
        worker_pool.mark_local_ok()
    response.set_header("X-Cache", "MISS")
    response.set_header("X-Served-By", "local")
    if store_in_cache and ttl > 0:
        cache.set(cache_key, body, ttl)
    return body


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


@route("/health/test-node", method="GET")
def test_node():
    """Live diagnostic: test Amazon price-stock directly on `local` (cPanel) or a configured worker node."""
    import time
    raw = query_dict()
    target = (raw.get("target") or "local").strip().rstrip("/")
    asin = (raw.get("product") or "B07QSFHT27").strip().upper()
    t0 = time.perf_counter()

    if target == "local":
        try:
            cache.set_bypass(True)
            res = products.price_stock([asin], country="US")
        except Exception as e:
            return json_response({
                "target": "local",
                "ok": False,
                "latency_ms": round((time.perf_counter() - t0) * 1000),
                "error": f"{type(e).__name__}: {e}",
            })
        finally:
            cache.set_bypass(False)
        ms = round((time.perf_counter() - t0) * 1000)
        item = (res.get("products") or [{}])[0]
        err = item.get("error")
        return json_response({
            "target": "local",
            "ok": not bool(err),
            "latency_ms": ms,
            "asin": asin,
            "price": (item.get("price") or {}).get("amount"),
            "stock": item.get("stock_status"),
            "error": err,
        })

    if target not in worker_pool.NODES:
        return json_response({"target": target, "ok": False, "error": "Unknown node URL (not in WORKER_NODES)"}, 400)

    try:
        resp = worker_pool._http_session().get(
            f"{target}/products/price-stock?products={asin}&country=US&fresh=true",
            headers={worker_pool.ROUTER_HOP_HEADER: "1", "Accept": "application/json"},
            timeout=25,
        )
        ms = round((time.perf_counter() - t0) * 1000)
        if resp.status_code != 200:
            return json_response({"target": target, "ok": False, "status": resp.status_code, "latency_ms": ms, "error": f"HTTP {resp.status_code}"})
        data = json.loads(resp.text or "{}")
        item = (data.get("products") or [{}])[0]
        err = item.get("error")
        return json_response({
            "target": target,
            "ok": not bool(err),
            "status": 200,
            "latency_ms": ms,
            "asin": asin,
            "price": (item.get("price") or {}).get("amount"),
            "stock": item.get("stock_status"),
            "error": err,
        })
    except Exception as e:
        return json_response({
            "target": target,
            "ok": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "error": f"{type(e).__name__}: {e}",
        })


@route("/docs", method="GET")
@route("/docs/", method="GET")
def docs_page():
    response.content_type = "text/html; charset=utf-8"
    return docs_ui.DOCS_HTML


@route("/docs/spec.json", method="GET")
def docs_spec():
    return json_response(docs_ui.build_spec(ENDPOINTS))
