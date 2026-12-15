"""/amazon/products/* — product page details, offers (aodAjaxMain), the
variation matrix, top reviews + AI summary, bulk lookups and the
scrape-by-url dispatcher.

Reviews: Amazon renders the product page's top reviews inline only for
sessions in its "C" treatment (about half of new sessions, sticky per
session); the others ("T1") get an empty reviews medley, and every review
ajax route is login-gated. `_product_page` therefore drops the session and
re-fetches until a page carries reviews (bounded by REVIEW_ATTEMPTS_*),
and stops doing so on a marketplace that has served nothing but T1 pages
lately (`reviews_hidden`): amazon.com put every signed-out session in T1
(11 Dec 2026: 0 of 12 fresh sessions, a real Chrome on a US home exit
too, desktop and phone, while GB, DE, IN and JP still served C), so each
US details call loaded its page twice and each reviews call five times
for nothing.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import threading

import cache
from amazon import fetch, parsers as P, refs, sites
from amazon.shared import context, fan_out, paged_result

REVIEW_ATTEMPTS_DETAILS = 2      # fetches spent looking for inline reviews on /products/details
REVIEW_ATTEMPTS_REVIEWS = 5      # … on /products/reviews (reviews are the whole point there)
# T1 sessions in a row on one marketplace after which its calls stop re-fetching for reviews. With about half
# of fresh sessions in C, 8 in a row by chance is under 1 in 100; one page with reviews starts the count again
# (the session pool retires every session within AMAZON_SESSION_MAX_AGE, so fresh sessions keep sampling).
REVIEWS_HIDDEN_STREAK = 8
OFFERS_PER_PAGE = 10
BULK_MAX = 30
CONDITIONS = {"all": None, "new": "new", "used": "usedAcceptable", "used_like_new": "usedLikeNew",
              "used_very_good": "usedVeryGood", "used_good": "usedGood", "used_acceptable": "usedAcceptable",
              "collectible": "collectible"}
# How the heading of a new offer starts in the offers list, lowercased, per storefront language: "New", "Neu" (de),
# "Neuf" (fr), "Nuevo" (es), "Nuovo" (it), "Novo" (pt), "Nieuw" (nl), "Ny" (sv), "Nowy" (pl), "Yeni" (tr), "新品" (ja),
# "全新" (zh), "جديد" (ar). A used offer starts with its own word in each ("Gebraucht - Wie neu", "D'occasion - Comme neuf").
NEW_CONDITIONS = ("new", "neu", "nuevo", "nuovo", "novo", "nieuw", "ny", "nowy", "nowe", "yeni", "新品", "全新", "جديد")


_t1_streak = {}                 # marketplace -> sessions in a row that rendered a T1 page (no inline reviews)
_t1_lock = threading.Lock()


def _note_reviews(country, html, is_last=False):
    """Count this page's session toward its marketplace's T1 streak; True
    when it is a T1 page (no inline reviews: a fresh session may render
    them).

    `is_last`: the call's last look. Its T1 page is not counted, because its
    session is kept: a later call rides the same session again, counts it
    there and drops it. Counted on both, one session was two of the streak,
    8 pages in a row were 5 sessions (1 in 32 by chance, not 1 in 256), and
    a marketplace that renders reviews for half its sessions was taken for
    one that hides them until its sessions aged out."""
    has_reviews = 'data-hook="review"' in html
    is_t1 = not has_reviews and P.review_treatment(html) == "T1"
    with _t1_lock:
        if has_reviews:
            _t1_streak[country] = 0
        elif is_t1 and not is_last:
            _t1_streak[country] = _t1_streak.get(country, 0) + 1
    return is_t1


def reviews_hidden(country):
    """True while the marketplace's last REVIEWS_HIDDEN_STREAK sessions all
    rendered T1 pages: Amazon shows signed-out visitors no review text
    there, and a fresh session would only render the same page again."""
    return _t1_streak.get(country, 0) >= REVIEWS_HIDDEN_STREAK


def _product_page(asin, site, locale, postal_code=None, want_reviews=False, attempts=1):
    """The dp page HTML, re-fetched on a fresh session while it is a T1 page
    (when reviews are wanted). A page in any other state is final: a product
    without reviews renders the same on every session, and re-fetching it on
    the same session (as before) rendered the same page again."""
    html = None
    for attempt in range(max(attempts, 1)):
        html = fetch.page(site["country"], f"/dp/{asin}", {"th": "1", "psc": "1"}, referer=f"{site['base']}/s?k={asin}",
                          postal_code=postal_code, language=locale, label=f"product {asin}")
        is_last = attempt >= attempts - 1
        if not want_reviews or not _note_reviews(site["country"], html, is_last):
            break
        if is_last or reviews_hidden(site["country"]):
            break
        fetch.drop_session(site["country"], "page", locale)
    return html


def _looks_like_storefront(html):
    """A full storefront page (nav bar + a real body) as opposed to a
    challenge / interstitial / stub that slipped past the block checks."""
    return len(html or "") > 100_000 and ('id="navbar' in html or 'id="nav-logo' in html)


NO_TITLE_RETRIES = 2            # fresh sessions spent on a page that rendered without a product title


def _product_data(product, site, locale, postal_code=None, want_reviews=False, attempts=1):
    """(html, parsed) of a product page. A page without a title is rendered
    again on a fresh session, NO_TITLE_RETRIES times, whatever it looks
    like: a removed ASIN is Amazon's own HTTP 404 (fetch raises
    AmazonNotFound at once), so a 200 page with no title is first of all a
    check the fetch layer did not recognise. The checkpoint page was one
    (fetch.is_checkpoint): full size, nav bar and all, it passed for a
    storefront page and live products answered "no product page" on every
    call the marked session served (2026-12-10).

    Still no title after the retries: a stub / interstitial is raised as
    AmazonBlocked, and only a full storefront page is "no product page"."""
    html = _product_page(product, site, locale, postal_code, want_reviews=want_reviews, attempts=attempts)
    data = P.product_page(html, site)
    for _ in range(NO_TITLE_RETRIES):
        if data.get("title"):
            break
        fetch.dump_debug(f"no_title_{product}", html)
        fetch.drop_session(site["country"], "page", locale)
        html = _product_page(product, site, locale, postal_code, want_reviews=want_reviews, attempts=attempts)
        data = P.product_page(html, site)
    if not data.get("title"):
        if not _looks_like_storefront(html):
            raise fetch.AmazonBlocked(f"product {product}: Amazon answered a bot-check page instead of the product (retry)")
        raise fetch.AmazonNotFound(f"product {product}: no product page (unavailable or removed)")
    return html, data


def fill_from_offers(data, html, first_offers):
    """Price, availability and seller of a product whose page has no
    featured offer, read from its offers list.

    When no offer holds the buy box the page shows a "See All Buying
    Options" button in place of the price: no price, no availability line
    and no seller are on it, and details / bulk answered all three as null
    for a product on sale (amazon.com, 9 Dec 2026: AirPods Pro 3 B0FQFB8FMG
    answered `price: null` while its offers list held 6 offers from $233.01;
    JBL Go 4 B0CTNWBT1Z the day before). The best sellers list shows the
    same product as "6 offers from $233.01".

    `first_offers()` returns the first page of the offers list, in Amazon's
    own order (cheapest landed price first). The first new offer is taken,
    the first offer of any condition when none is new. `buybox` stays null:
    there is none, which is how a caller tells this price from a buy-box
    price. A product with a price, or without the button, is left as it is,
    and so is one whose offers list cannot be read."""
    if (data.get("price") or {}).get("amount") is not None:
        return data
    label = P.buying_options_label(html)
    if not label:
        return data
    try:
        rows = first_offers()
    except (fetch.AmazonUpstreamError, fetch.AmazonNotFound, fetch.AmazonBadRequest):
        return data
    rows = [o for o in rows or [] if (o.get("price") or {}).get("amount") is not None]
    offer = next((o for o in rows if (o.get("condition") or "").lower().startswith(NEW_CONDITIONS)), rows[0] if rows else None)
    if offer is None:
        return data
    price = offer["price"]
    amount, list_price = price["amount"], price.get("list_price")
    saved = round(list_price - amount, 2) if list_price and list_price > amount else None
    data["price"] = {"amount": amount, "currency": price.get("currency"), "list_price": list_price,
                     "savings_percent": price.get("savings_percent"), "savings_amount": saved, "unit_price": None}
    data["availability"] = {"text": label, "is_in_stock": True, "quantity_left": None}
    return data


def _first_offers(asin, country, language, postal_code):
    return lambda: offers(asin, country, language, postal_code=postal_code)["offers"]


def _summary_cache_key(asin, country, language, postal_code):
    return cache.make_key("/products/_summary", {
        "asin": asin,
        "country": country,
        "language": language,
        "postal_code": postal_code,
    })


def _extract_physical_specs(data):
    """Extract physical `weight` and `dimensions` from parsed `details` / `overview`.
    Prioritizes Package/Shipping Weight over Item Weight (which on multi-pack food/treats
    is often a single unit/serving like '1.21 ounces' instead of the full package)."""
    import re
    det = data.get("details") or {}
    ov = data.get("overview") or {}

    def _weight_in_dims(val):
        if not val or ";" not in str(val):
            return None
        tail = str(val).split(";")[-1].strip()
        return tail if re.search(r"\d", tail) else None

    weight = None
    for k in ("package_weight", "item_package_weight", "shipping_weight", "gross_weight"):
        v = det.get(k) or ov.get(k)
        if v:
            weight = v
            break
    if not weight:
        weight = _weight_in_dims(det.get("package_dimensions") or ov.get("package_dimensions"))
    if not weight:
        for k in ("item_weight", "net_weight", "weight"):
            v = det.get(k) or ov.get(k)
            if v:
                weight = v
                break
    if not weight:
        weight = _weight_in_dims(det.get("product_dimensions") or ov.get("product_dimensions"))

    dimensions = None
    for k in ("package_dimensions", "product_dimensions", "item_dimensions_lxwxh", "item_dimensions", "dimensions"):
        v = det.get(k) or ov.get(k)
        if v:
            dimensions = v
            break
    return weight, dimensions


def _empty_variant_payload(error=None, asin_mismatch=False):
    out = {
        "title": None,
        "description": None,
        "bullets": [],
        "aplus_description": None,
        "price": None,
        "list_price": None,
        "has_buybox": False,
        "available": False,
        "is_in_stock": None,
        "availability": None,
        "image": None,
        "images": [],
        "rating": None,
        "review_count": None,
        "rating_scope": None,
        "weight": None,
        "dimensions": None,
        "price_fetched": False,
    }
    if asin_mismatch:
        out["asin_mismatch"] = True
    if error:
        out["error"] = error
    return out


def _variant_payload(v_data, has_buybox_price, parent_review_count=None, has_parent_family=False):
    """Build rich per-variant payload (description, bullets, separate aplus_description,
    price, list_price, has_buybox, available, gallery images, rating, review_count,
    rating_scope, weight, dimensions, and Amazon's actual variant title)."""
    v_imgs = [img["link"] for img in (v_data.get("images") or []) if isinstance(img, dict) and img.get("link")]
    v_avail = v_data.get("availability") or {}
    v_price = v_data.get("price") or {}
    v_rating = v_data.get("rating") or {}
    v_bullets = v_data.get("bullets") or []
    v_desc = v_data.get("description") or ("\n".join(v_bullets) if v_bullets else None)
    weight, dimensions = _extract_physical_specs(v_data)
    r_avg = v_rating.get("average")
    r_cnt = v_rating.get("count")
    if r_avg is None and r_cnt is None:
        r_scope = None
    elif has_parent_family and parent_review_count is not None and r_cnt == parent_review_count:
        r_scope = "parent"
    else:
        r_scope = "variant"
    return {
        "title": v_data.get("title"),
        "description": v_desc,
        "bullets": v_bullets,
        "aplus_description": v_data.get("aplus_description"),
        "price": v_data.get("price"),
        "list_price": v_price.get("list_price"),
        "has_buybox": bool(v_data.get("buybox") and has_buybox_price),
        "available": bool(v_avail.get("is_in_stock")),
        "is_in_stock": v_avail.get("is_in_stock"),
        "availability": v_data.get("availability"),
        "image": v_imgs[0] if v_imgs else None,
        "images": v_imgs,
        "rating": r_avg,
        "review_count": r_cnt,
        "rating_scope": r_scope,
        "weight": weight,
        "dimensions": dimensions,
        "price_fetched": True,
    }


def _single_details(asin, site, locale, country, language, postal_code):
    single_key = cache.make_key("/products/details", {
        "product": asin,
        "country": site["country"],
        "language": language,
        "postal_code": postal_code,
    })
    cached = cache.get(single_key)
    if cached is not None:
        try:
            return json.loads(cached)
        except Exception:
            pass
    html, data = _product_data(asin, site, locale, postal_code, want_reviews=False, attempts=1)
    data["asin"] = data.get("asin") or asin
    data["link"] = P.product_link(site, data["asin"])
    has_bb_price = (data.get("price") or {}).get("amount") is not None
    out = fill_from_offers(data, html, _first_offers(data["asin"], country, language, postal_code))
    out["has_buybox"] = bool(out.get("buybox") and has_bb_price)
    weight, dimensions = _extract_physical_specs(out)
    out["weight"] = weight
    out["dimensions"] = dimensions
    cache.set(single_key, json.dumps(out, ensure_ascii=False), cache.ttl_for("/products/details"))
    cache.set(
        _summary_cache_key(out["asin"], site["country"], language, postal_code),
        json.dumps(_summary(out), ensure_ascii=False),
        cache.ttl_for("/products/bulk"),
    )
    return out


def details(product, country=None, language=None, postal_code=None):
    site, locale = context(country, language)
    if isinstance(product, list):
        asins = list(dict.fromkeys(product))[:BULK_MAX]

        def one(asin):
            return _single_details(asin, site, locale, country, language, postal_code)

        results = fan_out(one, asins, workers=min(10, len(asins)))
        rows = []
        for asin, res in zip(asins, results):
            if isinstance(res, Exception):
                rows.append({"asin": asin, "error": str(res) or type(res).__name__})
            else:
                rows.append(res)
        return {"products": rows, "count": len(rows), "country": site["country"], "domain": site["host"]}

    return _single_details(product, site, locale, country, language, postal_code)


def full_details(product, country=None, language=None, postal_code=None,
                 include_offers=True, include_variation_prices=True, max_variations=10):
    """All-in-one product endpoint: full details, consolidated pricing_summary,
    stock_summary, seller offers, and per-variant price/stock/image in one call."""
    site, locale = context(country, language)

    def _safe_offers(target_asin):
        try:
            res = offers(target_asin, country, language, postal_code=postal_code)
            rows = res.get("offers") or []
            total = (res.get("pagination") or {}).get("total_count")
            return rows, (total if total is not None else len(rows))
        except (fetch.AmazonUpstreamError, fetch.AmazonNotFound, fetch.AmazonBadRequest):
            return [], None

    # Fetch product page and offers in parallel when include_offers is enabled
    if include_offers:
        with ThreadPoolExecutor(max_workers=2) as pool:
            page_fut = pool.submit(_product_data, product, site, locale, postal_code, False, 1)
            offers_fut = pool.submit(_safe_offers, product)
            html, data = page_fut.result()
            offers_rows, offers_total = offers_fut.result()
    else:
        html, data = _product_data(product, site, locale, postal_code, want_reviews=False, attempts=1)
        offers_rows, offers_total = [], None

    asin = data.get("asin") or product
    data["asin"] = asin
    data["link"] = P.product_link(site, asin)

    has_buybox_price = (data.get("price") or {}).get("amount") is not None

    if not include_offers and not has_buybox_price:
        offers_rows, offers_total = _safe_offers(asin)

    if not has_buybox_price and offers_rows:
        fill_from_offers(data, html, lambda: offers_rows)

    priced_offers = [o for o in offers_rows if (o.get("price") or {}).get("amount") is not None]
    new_offer_amounts = [
        o["price"]["amount"]
        for o in priced_offers
        if (o.get("condition") or "").lower().startswith(NEW_CONDITIONS)
    ]
    all_offer_amounts = [o["price"]["amount"] for o in priced_offers]

    price_block = data.get("price") or {}
    current_amount = price_block.get("amount")
    if current_amount is None and new_offer_amounts:
        current_amount = min(new_offer_amounts)
    elif current_amount is None and all_offer_amounts:
        current_amount = min(all_offer_amounts)

    price_source = (
        "buybox" if has_buybox_price
        else ("offers_fallback" if current_amount is not None else "unavailable")
    )

    avail = data.get("availability") or {}
    buybox = data.get("buybox") or {}
    pinned_offer = next((o for o in offers_rows if o.get("is_pinned")), offers_rows[0] if offers_rows else {})
    ships_from = buybox.get("ships_from") or pinned_offer.get("ships_from")
    is_fba = bool(buybox.get("is_fulfilled_by_amazon") or pinned_offer.get("is_fulfilled_by_amazon"))
    is_sold_by_amz = bool(buybox.get("is_sold_by_amazon") or pinned_offer.get("is_sold_by_amazon"))
    seller_name = (buybox.get("seller") or {}).get("name") or (pinned_offer.get("seller") or {}).get("name")

    data["pricing_summary"] = {
        "current_price": current_amount,
        "currency": price_block.get("currency") or site["currency"],
        "list_price": price_block.get("list_price"),
        "savings_amount": price_block.get("savings_amount"),
        "savings_percent": price_block.get("savings_percent"),
        "lowest_new_price": min(new_offer_amounts) if new_offer_amounts else None,
        "lowest_offer_price": min(all_offer_amounts) if all_offer_amounts else None,
        "has_buybox": bool(data.get("buybox") and has_buybox_price),
        "price_source": price_source,
    }
    data["stock_summary"] = {
        "is_in_stock": bool(avail.get("is_in_stock")),
        "status_text": avail.get("text"),
        "quantity_left": avail.get("quantity_left"),
        "is_fulfilled_by_amazon": is_fba,
        "is_sold_by_amazon": is_sold_by_amz,
        "ships_from": ships_from,
        "seller_name": seller_name,
    }
    data["offers"] = offers_rows
    data["offers_count"] = offers_total if offers_total is not None else len(offers_rows)

    weight, dimensions = _extract_physical_specs(data)
    data["has_buybox"] = bool(data.get("buybox") and has_buybox_price)
    data["weight"] = weight
    data["dimensions"] = dimensions

    # Enrich variations with per-variant title, description/bullets, separate aplus_description,
    # price, list_price, has_buybox, available, gallery images, rating/review_count, weight & dimensions.
    variations_block = data.get("variations")
    if include_variation_prices and variations_block and variations_block.get("products"):
        v_products = variations_block["products"]
        parent_rev_cnt = (data.get("rating") or {}).get("count")
        has_parent_family = bool(variations_block.get("parent_asin")) and len(v_products) > 1

        other_asins = [
            v["asin"] for v in v_products
            if v.get("asin") and v["asin"] != asin
        ][:max(0, (max_variations or 10) - 1)]

        def _fetch_variant(v_asin):
            v_data = _single_details(v_asin, site, locale, country, language, postal_code)
            returned_asin = (v_data.get("asin") or "").upper()
            if returned_asin and returned_asin != v_asin.upper():
                # Amazon redirected /dp/<child> to parent/sibling ASIN — NEVER copy wrong bullets/images/price
                return _empty_variant_payload(
                    error=f"Amazon redirected {v_asin} to {returned_asin}",
                    asin_mismatch=True,
                )
            has_v_bb = bool(v_data.get("has_buybox")) if "has_buybox" in v_data else bool(
                v_data.get("buybox") and (v_data.get("price") or {}).get("amount") is not None
            )
            return _variant_payload(
                v_data, has_v_bb,
                parent_review_count=parent_rev_cnt,
                has_parent_family=has_parent_family,
            )

        fetched_map = {}
        if other_asins:
            v_results = fan_out(_fetch_variant, other_asins, workers=min(10, len(other_asins)))
            for v_asin, res in zip(other_asins, v_results):
                if isinstance(res, Exception):
                    fetched_map[v_asin] = _empty_variant_payload(error=str(res) or type(res).__name__)
                else:
                    fetched_map[v_asin] = res

        current_payload = _variant_payload(
            data, has_buybox_price,
            parent_review_count=parent_rev_cnt,
            has_parent_family=has_parent_family,
        )
        for v in v_products:
            v_asin = v.get("asin")
            if v_asin == asin:
                v.update(current_payload)
            elif v_asin in fetched_map:
                v.update(fetched_map[v_asin])
            else:
                for k, dv in _empty_variant_payload().items():
                    v.setdefault(k, dv)
                v["price_fetched"] = False

        variations_block["prices_fetched_count"] = sum(1 for v in v_products if v.get("price_fetched"))

    return data


def offers(product, country=None, language=None, page=1, condition="all", prime_only=None, postal_code=None):
    site, locale = context(country, language)
    params = {"asin": product, "pc": "dp", "experienceId": "aodAjaxMain"}
    filters = {}
    token = CONDITIONS.get(condition or "all")
    if token:
        filters[token] = True
    if prime_only:
        filters["primeEligible"] = True
    if filters:
        import json
        params["filters"] = json.dumps({"all": True, **filters}, separators=(",", ":"))
    if page > 1:
        params["pageno"] = str(page)
        params["isonlyrenderofferlist"] = "true"
    html = fetch.ajax(site["country"], "/gp/product/ajax/aodAjaxMain", params, referer=P.product_link(site, product),
                      locate=True, postal_code=postal_code, language=locale, label=f"offers {product}")
    data = P.offers_page(html, site)
    rows = data["offers"]
    total = data.get("other_offers_count")
    pinned = [o for o in rows if o["is_pinned"]]
    total_count = (total + len(pinned)) if total is not None else None
    out = paged_result("offers", rows, page, OFFERS_PER_PAGE, total=total_count if page == 1 else None,
                       has_more=data.get("has_more") if page == 1 else len([o for o in rows if not o["is_pinned"]]) >= OFFERS_PER_PAGE,
                       asin=product, title=data.get("title"), rating=data.get("rating"), condition=condition or "all",
                       country=site["country"], domain=site["host"])
    if total_count is not None:
        out["pagination"]["total_count"] = total_count
        out["pagination"]["total_pages"] = max((total + OFFERS_PER_PAGE - 1) // OFFERS_PER_PAGE, 1) if total else 1
    return out


def variations(product, country=None, language=None):
    site, locale = context(country, language)
    # Reuse cached /products/details response if already fetched (0ms, zero extra Amazon hit)
    details_key = cache.make_key("/products/details", {
        "product": product,
        "country": site["country"],
        "language": language,
        "postal_code": None,
    })
    cached_details = cache.get(details_key)
    if cached_details:
        data = json.loads(cached_details)
    else:
        _, data = _product_data(product, site, locale)
    block = data.get("variations") or {"parent_asin": None, "current_asin": data.get("asin"), "dimensions": [], "products": [], "count": 0}
    return {"asin": data.get("asin") or product, "title": data.get("title"), "link": data.get("link"), **block,
            "country": site["country"], "domain": site["host"]}


def reviews(product, country=None, language=None):
    site, locale = context(country, language)
    html, data = _product_data(product, site, locale, want_reviews=True, attempts=REVIEW_ATTEMPTS_REVIEWS)
    rows = data.get("top_reviews") or []
    is_partial = not rows and P.review_treatment(html) == "T1"
    note = "Amazon shows the top reviews on the product page; full review pagination requires a signed-in customer."
    if is_partial:
        note = (f"{site['host']} showed no review text on this product's page: Amazon shows signed-out visitors the rating, "
                "its AI summary and the review quotes in `customers_say` (`aspects[].snippets`, each with its `review_id`).")
    return {
        "asin": data.get("asin") or product,
        "title": data.get("title"),
        "link": data.get("link"),
        "rating": data.get("rating"),
        "customers_say": data.get("customers_say"),
        "reviews": rows,
        "count": len(rows),
        "is_partial": is_partial,
        "note": note,
        "country": site["country"],
        "domain": site["host"],
    }


def _summary(data):
    images = data.get("images") or []
    return {
        "asin": data.get("asin"), "title": data.get("title"), "link": data.get("link"), "brand": (data.get("brand") or {}).get("name"),
        "price": data.get("price"), "availability": data.get("availability"), "buybox": data.get("buybox"),
        "is_prime": data.get("is_prime"), "rating": {k: v for k, v in (data.get("rating") or {}).items() if k != "histogram"} or None,
        "bought_past_month": data.get("bought_past_month"), "badges": data.get("badges"), "deal_badge": data.get("deal_badge"),
        "coupon": data.get("coupon"), "image": images[0]["link"] if images else None, "images_count": len(images),
        "best_sellers_rank": data.get("best_sellers_rank"), "categories": [c["name"] for c in data.get("categories") or []],
        "variations_count": (data.get("variations") or {}).get("count"), "parent_asin": (data.get("variations") or {}).get("parent_asin"),
    }


def bulk(products, country=None, language=None, postal_code=None):
    site, locale = context(country, language)
    asins = list(dict.fromkeys(products))[:BULK_MAX]
    ttl = cache.ttl_for("/products/bulk")

    cached_rows = {}
    to_fetch = []
    for asin in asins:
        raw = cache.get(_summary_cache_key(asin, site["country"], language, postal_code))
        if raw is not None:
            try:
                cached_rows[asin] = json.loads(raw)
                continue
            except Exception:
                pass
        to_fetch.append(asin)

    def one(asin):
        html, data = _product_data(asin, site, locale, postal_code)
        data["asin"] = data.get("asin") or asin
        data["link"] = P.product_link(site, data["asin"])
        summary = _summary(fill_from_offers(data, html, _first_offers(data["asin"], country, language, postal_code)))
        cache.set(
            _summary_cache_key(asin, site["country"], language, postal_code),
            json.dumps(summary, ensure_ascii=False),
            ttl,
        )
        return summary

    fetched = {}
    if to_fetch:
        results = fan_out(one, to_fetch, workers=min(10, len(to_fetch)))
        for asin, result in zip(to_fetch, results):
            if isinstance(result, Exception):
                fetched[asin] = {"asin": asin, "error": str(result) or type(result).__name__}
            else:
                fetched[asin] = result

    rows = [cached_rows[asin] if asin in cached_rows else fetched[asin] for asin in asins]
    return {"products": rows, "count": len(rows), "country": site["country"], "domain": site["host"]}


def _price_stock_cache_key(asin, country, language, postal_code):
    return cache.make_key("/products/_price_stock_v2", {
        "asin": asin,
        "country": country,
        "language": language,
        "postal_code": postal_code,
    })


def price_stock(products, country=None, language=None, postal_code=None):
    """Ultra-fast bulk price, stock & title lookup for up to 30 ASINs.

    Uses Amazon's lightweight aodAjaxMain fragment (~40-100 KB, ~0.5s) instead
    of full /dp/ product pages (~2.5 MB, ~3.5s) — ~5x faster for price/stock sync.
    """
    site, locale = context(country, language)
    asins = list(dict.fromkeys(products))[:BULK_MAX]
    ttl = cache.ttl_for("/products/price-stock")

    cached_rows = {}
    to_fetch = []
    for asin in asins:
        raw = cache.get(_price_stock_cache_key(asin, site["country"], language, postal_code))
        if raw is not None:
            try:
                cached_rows[asin] = json.loads(raw)
                continue
            except Exception:
                pass
        to_fetch.append(asin)

    def one(asin):
        params = {"asin": asin, "pc": "dp", "experienceId": "aodAjaxMain"}
        html = fetch.ajax(
            site["country"],
            "/gp/product/ajax/aodAjaxMain",
            params,
            referer=P.product_link(site, asin),
            locate=True,
            postal_code=postal_code,
            language=locale,
            label=f"price_stock {asin}",
        )
        parsed = P.offers_page(html, site)
        offers_rows = parsed.get("offers") or []
        priced = [o for o in offers_rows if (o.get("price") or {}).get("amount") is not None]
        pinned = next((o for o in priced if o.get("is_pinned")), None)
        new_priced = [o for o in priced if (o.get("condition") or "").lower().startswith(NEW_CONDITIONS)]
        primary = pinned or (new_priced[0] if new_priced else (priced[0] if priced else None))

        lowest_new = min((o["price"]["amount"] for o in new_priced), default=None)
        in_stock = primary is not None
        total_other = parsed.get("other_offers_count")
        pinned_count = sum(1 for o in offers_rows if o.get("is_pinned"))
        offers_count = (total_other + pinned_count) if total_other is not None else len(offers_rows)

        row = {
            "asin": asin,
            "title": parsed.get("title"),
            "link": P.product_link(site, asin),
            "image": parsed.get("image"),
            "price": primary["price"] if primary else None,
            "is_in_stock": in_stock,
            "stock_status": "In Stock" if in_stock else "Out of Stock",
            "max_quantity": primary.get("max_quantity") if primary else None,
            "has_buybox": bool(pinned),
            "offers_count": offers_count,
            "lowest_new_price": lowest_new,
            "seller": (primary.get("seller") or {}).get("name") if primary else None,
            "is_fulfilled_by_amazon": bool(primary.get("is_fulfilled_by_amazon")) if primary else False,
            "is_prime": bool(primary.get("is_prime")) if primary else False,
        }
        cache.set(
            _price_stock_cache_key(asin, site["country"], language, postal_code),
            json.dumps(row, ensure_ascii=False),
            ttl,
        )
        return row

    fetched = {}
    if to_fetch:
        results = fan_out(one, to_fetch, workers=min(10, len(to_fetch)))
        for asin, result in zip(to_fetch, results):
            if isinstance(result, Exception):
                fetched[asin] = {"asin": asin, "error": str(result) or type(result).__name__}
            else:
                fetched[asin] = result

    rows = [cached_rows[asin] if asin in cached_rows else fetched[asin] for asin in asins]
    return {"products": rows, "count": len(rows), "country": site["country"], "domain": site["host"]}


def scrape_url(url, language=None, postal_code=None):
    """Any Amazon link -> the matching endpoint's result (+ `page_type`)."""
    from amazon import influencers, rankings, search, sellers
    country = refs.country_of(url) or sites.DEFAULT_COUNTRY
    kind = refs.page_type(url)
    from urllib.parse import parse_qs, urlparse
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    if kind == "product":
        out = details(refs.resolve_product(url), country, language, postal_code)
    elif kind == "seller":
        out = sellers.profile(refs.resolve_seller(url), country, language)
    elif kind == "influencer":
        out = influencers.profile(refs.resolve_influencer(url), country, language)
    elif kind == "influencer_post":
        post = refs.resolve_post(url)
        out = influencers.post_products(post, country, language)
    elif kind == "bestsellers":
        path = parsed.path.lower()
        list_type = "new_releases" if "new-releases" in path else "movers_and_shakers" if "movers" in path else \
            "most_wished_for" if "wished" in path else "most_gifted" if "gifted" in path else "best_sellers"
        out = rankings.bestsellers(refs.resolve_bestseller_category(url), list_type=list_type, country=country, language=language,
                                  page=int((query.get("pg") or ["1"])[0]) if (query.get("pg") or ["1"])[0].isdigit() else 1)
    elif kind == "deals":
        out = rankings.deals(country=country, language=language, collection=(query.get("bubble-id") or [None])[0])
    elif kind == "search":
        keyword = (query.get("k") or query.get("keywords") or [None])[0]
        me = (query.get("me") or [None])[0]
        node = None
        try:
            node = refs.resolve_node(url)
        except ValueError:
            pass
        page = int((query.get("page") or ["1"])[0]) if (query.get("page") or ["1"])[0].isdigit() else 1
        if me:
            out = sellers.products(me, country, language, page=page, query=keyword)
        elif keyword:
            out = search.search(keyword, country, language, page=page, category=(query.get("i") or [None])[0], node=node)
        elif node:
            out = search.category_products(node, country, language, page=page)
        else:
            raise fetch.AmazonBadRequest("search link carries no keyword, seller or browse node")
    else:
        raise fetch.AmazonBadRequest("unsupported Amazon link: use a product, search, category, best sellers, deals, seller or influencer page")
    return {"page_type": kind, "url": url, "country": country, **out}
