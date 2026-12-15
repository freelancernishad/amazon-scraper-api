"""Interactive local API Docs & Playground UI served at /docs.

Introspects routes.ENDPOINTS and their marshmallow schemas dynamically so the
documentation and live tester always match the running API.
"""
from marshmallow import fields as ma_fields, missing, validate

from amazon import schemas, sites
from schema_fields import ChoiceField, Flag


ENDPOINT_META = {
    "/products/full": {
        "group": "Products",
        "title": "Full Product + Price + Stock + Variants (All-in-One)",
        "summary": "Everything in one call: full product details, pricing_summary, stock_summary, seller offers, and per-variant price, stock & image.",
        "examples": {
            "product": "B07QSFHT27",
            "country": "US",
            "include_offers": "true",
            "include_variation_prices": "true",
            "max_variations": "10",
        },
    },
    "/products/price-stock": {
        "group": "Products",
        "title": "Fast Price, Stock, Title & Image (Ultra-Fast Bulk)",
        "summary": "Ultra-fast (~0.5s/item) price, stock status, title, image & seller lookup for up to 30 ASINs using Amazon's lightweight AJAX endpoint (~5x faster than /products/bulk).",
        "examples": {"products": "B07QSFHT27,B07Y1ND3TB", "country": "US"},
    },
    "/products/details": {
        "group": "Products",
        "title": "Product Details (Single or Bulk)",
        "summary": "Full product details (price, stock, buybox, seller, images, specs, rating, variations) for 1 ASIN or up to 30 comma-separated ASINs in parallel.",
        "examples": {"product": "B07QSFHT27", "country": "US"},
    },
    "/products/bulk": {
        "group": "Products",
        "title": "Bulk Products",
        "summary": "Summary (price, stock, rating, image, brand) for up to 30 comma-separated ASINs or Amazon links.",
        "examples": {"products": "B07QSFHT27,B09V3KXJPB", "country": "US"},
    },
    "/products/offers": {
        "group": "Products",
        "title": "Product Offers",
        "summary": "All seller offers for a product with price, condition, shipping & Prime eligibility.",
        "examples": {"product": "B07QSFHT27", "country": "US"},
    },
    "/products/variations": {
        "group": "Products",
        "title": "Product Variations",
        "summary": "Every size, color & style variation with its own ASIN.",
        "examples": {"product": "B07QSFHT27", "country": "US"},
    },
    "/products/reviews": {
        "group": "Products",
        "title": "Product Reviews",
        "summary": "Star rating histogram, AI 'Customers say' summary & top inline reviews.",
        "examples": {"product": "B07QSFHT27", "country": "US"},
    },
    "/products/lookup": {
        "group": "Products",
        "title": "Product Lookup by Barcode",
        "summary": "Find Amazon products matching a UPC, EAN, GTIN or ISBN.",
        "examples": {"identifier": "0194253408352", "country": "US"},
    },
    "/products/search-by-image": {
        "group": "Products",
        "title": "Search By Image",
        "summary": "Find matching products from any public image URL (JPEG, PNG, WEBP, GIF).",
        "examples": {"image": "https://m.media-amazon.com/images/I/61n6j7tPrvL._AC_SL1500_.jpg", "country": "US"},
    },
    "/search": {
        "group": "Search & Categories",
        "title": "Search Products",
        "summary": "Search Amazon with sort, price range, brand, Prime, rating & deal filters.",
        "examples": {"query": "raspberry pi", "country": "US", "sort": "best_sellers"},
    },
    "/search/autocomplete": {
        "group": "Search & Categories",
        "title": "Search Autocomplete",
        "summary": "Live Amazon search-box keyword suggestions.",
        "examples": {"query": "laptop", "country": "US"},
    },
    "/categories": {
        "group": "Search & Categories",
        "title": "Categories",
        "summary": "All top-level departments / categories for a marketplace.",
        "examples": {"country": "US"},
    },
    "/categories/tree": {
        "group": "Search & Categories",
        "title": "Category Tree",
        "summary": "Parent and child categories for a browse node ID or category link.",
        "examples": {"category": "172282", "country": "US"},
    },
    "/categories/products": {
        "group": "Search & Categories",
        "title": "Category Products",
        "summary": "Products inside a browse node / category with full sorting & filtering.",
        "examples": {"category": "172282", "country": "US"},
    },
    "/best-sellers": {
        "group": "Rankings & Deals",
        "title": "Best Sellers",
        "summary": "Top 100 Best Sellers, New Releases, Movers & Shakers, Most Wished For or Most Gifted.",
        "examples": {"category": "electronics", "country": "US"},
    },
    "/best-sellers/categories": {
        "group": "Rankings & Deals",
        "title": "Best Seller Categories",
        "summary": "Category tree for Amazon Best Sellers lists.",
        "examples": {"country": "US"},
    },
    "/deals": {
        "group": "Rankings & Deals",
        "title": "Today's Deals",
        "summary": "Live deals with deal price, discount percentage, rating & end time.",
        "examples": {"country": "US"},
    },
    "/sellers/details": {
        "group": "Sellers & Influencers",
        "title": "Seller Details",
        "summary": "Seller profile, ratings & business info by seller ID or storefront URL.",
        "examples": {"seller": "A1H1EU8178QTRH", "country": "US"},
    },
    "/sellers/feedback": {
        "group": "Sellers & Influencers",
        "title": "Seller Feedback",
        "summary": "Customer feedback reviews for a seller.",
        "examples": {"seller": "A1H1EU8178QTRH", "country": "US"},
    },
    "/sellers/products": {
        "group": "Sellers & Influencers",
        "title": "Seller Products",
        "summary": "Catalog of products sold by a seller.",
        "examples": {"seller": "A1H1EU8178QTRH", "country": "US"},
    },
    "/influencers/details": {
        "group": "Sellers & Influencers",
        "title": "Influencer Details",
        "summary": "Amazon Influencer storefront profile.",
        "examples": {"influencer": "shop", "country": "US"},
    },
    "/influencers/posts": {
        "group": "Sellers & Influencers",
        "title": "Influencer Posts",
        "summary": "Idea lists, photos, videos & posts from an influencer storefront.",
        "examples": {"influencer": "shop", "country": "US"},
    },
    "/influencers/posts/products": {
        "group": "Sellers & Influencers",
        "title": "Influencer Post Products",
        "summary": "Products featured in a specific influencer post / idea list.",
        "examples": {"country": "US"},
    },
    "/scrape": {
        "group": "Universal",
        "title": "Scrape Any Amazon URL",
        "summary": "Paste any Amazon product, search, category, best sellers, deals, seller or influencer link.",
        "examples": {"url": "https://www.amazon.com/dp/B07QSFHT27"},
    },
}

FIELD_HINTS = {
    "product": "ASIN (e.g. B07QSFHT27) or any Amazon product URL",
    "products": "Up to 30 comma-separated ASINs or product URLs",
    "country": "2-letter marketplace ISO code (default US; auto-detected from URL)",
    "language": "Storefront locale, e.g. en_US, de_DE, fr_FR",
    "postal_code": "Local delivery ZIP/postal code for accurate buybox & shipping",
    "query": "Search keyword or Amazon search URL",
    "url": "Any Amazon URL (product, search, category, deals, seller, influencer)",
    "identifier": "Product barcode: UPC, EAN, GTIN or ISBN",
    "image": "Direct public URL to a product image (JPEG, PNG, WEBP, GIF)",
    "seller": "Seller ID (e.g. A1H1EU8178QTRH) or seller storefront URL",
    "influencer": "Influencer handle/name or storefront URL",
    "post": "Influencer post/list ID or URL",
    "category": "Category slug, browse node ID, or category URL",
    "node": "Browse node ID or category URL",
    "min_price": "Minimum price in marketplace currency",
    "max_price": "Maximum price in marketplace currency",
    "page": "Page number (1-based)",
    "include_offers": "Also fetch all seller offers & lowest offer prices (default true)",
    "include_variation_prices": "Also fetch price, stock & image for each variant (default true)",
    "max_variations": "Max number of variants to fetch prices for (default 10, max 30)",
}

SAMPLE_RESPONSES = {
    "/products/full": {
        "asin": "B07QSFHT27",
        "title": "PAVOI Gold Necklace for Women, 14K Gold Plated 1.5CT CZ Solitaire Choker",
        "link": "https://www.amazon.com/dp/B07QSFHT27",
        "brand": {"name": "PAVOI", "store_link": "https://www.amazon.com/stores/PAVOIJewelry/page/6D60F9B2-5B35-4871-AEF7-73C2BF359213"},
        "price": {"amount": 13.45, "currency": "USD", "list_price": None, "savings_percent": None, "savings_amount": None, "unit_price": None},
        "pricing_summary": {
            "current_price": 13.45,
            "currency": "USD",
            "list_price": None,
            "savings_amount": None,
            "savings_percent": None,
            "lowest_new_price": 13.45,
            "lowest_offer_price": 13.45,
            "has_buybox": True,
            "price_source": "buybox",
        },
        "stock_summary": {
            "is_in_stock": True,
            "status_text": "In Stock",
            "quantity_left": None,
            "is_fulfilled_by_amazon": True,
            "is_sold_by_amazon": False,
            "ships_from": "Amazon.com",
            "seller_name": "PAVOI Jewelry",
        },
        "availability": {"text": "In Stock", "is_in_stock": True, "quantity_left": None},
        "rating": {"average": 4.4, "count": 19489, "histogram": {"5_star": 72, "4_star": 12, "3_star": 7, "2_star": 3, "1_star": 6}},
        "bought_past_month": 6000,
        "categories": [{"name": "Clothing, Shoes & Jewelry", "node_id": "7141123011"}],
        "images": [{"link": "https://m.media-amazon.com/images/I/61KPcuen7IL._AC_SL1500_.jpg", "variant": "MAIN"}],
        "variations": {
            "parent_asin": "B0HTVSYNJC",
            "current_asin": "B07QSFHT27",
            "count": 5,
            "prices_fetched_count": 5,
            "products": [
                {
                    "asin": "B07QSFHT27",
                    "attributes": {"Color": "Yellow Gold", "Set name": "Round Cut"},
                    "is_current": True,
                    "price": {"amount": 13.45, "currency": "USD"},
                    "is_in_stock": True,
                    "image": "https://m.media-amazon.com/images/I/61KPcuen7IL._AC_SL1500_.jpg",
                    "price_fetched": True,
                },
                {
                    "asin": "B07QTFTCV2",
                    "attributes": {"Color": "White Gold", "Set name": "Round Cut"},
                    "is_current": False,
                    "price": {"amount": 14.95, "currency": "USD"},
                    "is_in_stock": True,
                    "image": "https://m.media-amazon.com/images/I/61n6j7tPrvL._AC_SL1500_.jpg",
                    "price_fetched": True,
                },
            ],
        },
        "offers": [
            {
                "condition": "New",
                "price": {"amount": 13.45, "currency": "USD"},
                "seller": {"name": "PAVOI Jewelry", "id": "A1H1EU8178QTRH", "rating": 4.0},
                "ships_from": "Amazon.com",
                "is_fulfilled_by_amazon": True,
                "is_pinned": True,
            }
        ],
        "offers_count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/price-stock": {
        "products": [
            {
                "asin": "B07Y1ND3TB",
                "title": "Blue Buffalo Health Bars Variety Pack Dog Biscuits, 16 oz, 3 ct",
                "link": "https://www.amazon.com/dp/B07Y1ND3TB",
                "image": "https://m.media-amazon.com/images/I/41rYAPNRvvL.jpg",
                "price": {"amount": 14.89, "currency": "USD", "list_price": None, "savings_percent": None},
                "is_in_stock": True,
                "stock_status": "In Stock",
                "max_quantity": None,
                "has_buybox": True,
                "offers_count": 4,
                "lowest_new_price": 14.89,
                "seller": "Amazon.com",
                "is_fulfilled_by_amazon": True,
                "is_prime": False,
            }
        ],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/details": {
        "asin": "B07QSFHT27",
        "title": "PAVOI Gold Necklace for Women, 14K Gold Plated 1.5CT CZ Solitaire Choker",
        "link": "https://www.amazon.com/dp/B07QSFHT27",
        "brand": {"name": "PAVOI", "store_link": "https://www.amazon.com/stores/PAVOIJewelry/page/6D60F9B2-5B35-4871-AEF7-73C2BF359213"},
        "price": {"amount": 13.45, "currency": "USD", "list_price": None},
        "availability": {"text": "In Stock", "is_in_stock": True, "quantity_left": None},
        "buybox": {"seller": {"name": "PAVOI Jewelry", "id": "A1H1EU8178QTRH"}, "is_fulfilled_by_amazon": False},
        "rating": {"average": 4.4, "count": 19489},
        "bought_past_month": 6000,
        "details": {"material": "Yellow Gold", "metal_type": "14k gold plated"},
        "images": [{"link": "https://m.media-amazon.com/images/I/61KPcuen7IL._AC_SL1500_.jpg", "variant": "MAIN"}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/bulk": {
        "products": [
            {
                "asin": "B07QSFHT27",
                "title": "PAVOI Gold Necklace for Women, 14K Gold Plated 1.5CT CZ Solitaire Choker",
                "link": "https://www.amazon.com/dp/B07QSFHT27",
                "brand": "PAVOI",
                "price": {"amount": 13.45, "currency": "USD"},
                "availability": {"text": "In Stock", "is_in_stock": True},
                "rating": {"average": 4.4, "count": 19489},
                "image": "https://m.media-amazon.com/images/I/61KPcuen7IL._AC_SL1500_.jpg",
            }
        ],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/offers": {
        "count": 4,
        "per_page": 10,
        "current_page": 1,
        "total_pages": 1,
        "next": None,
        "previous": None,
        "asin": "B07Y1ND3TB",
        "condition": "all",
        "offers": [
            {
                "condition": "New",
                "price": {"amount": 14.89, "currency": "USD"},
                "seller": {"name": "Amazon.com", "id": None},
                "ships_from": "Amazon.com",
                "is_fulfilled_by_amazon": True,
                "is_sold_by_amazon": True,
                "is_pinned": True,
            }
        ],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/variations": {
        "asin": "B07QSFHT27",
        "title": "PAVOI Gold Necklace for Women",
        "parent_asin": "B0HTVSYNJC",
        "current_asin": "B07QSFHT27",
        "dimensions": [{"key": "color_name", "name": "Color", "values": ["Rose Gold", "White Gold", "Yellow Gold"]}],
        "products": [
            {"asin": "B07QSFHT27", "attributes": {"Color": "Yellow Gold"}, "link": "https://www.amazon.com/dp/B07QSFHT27", "is_current": True}
        ],
        "count": 5,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/reviews": {
        "asin": "B07QSFHT27",
        "title": "PAVOI Gold Necklace for Women",
        "rating": {"average": 4.4, "count": 19489, "histogram": {"5_star": 72, "4_star": 12, "3_star": 7, "2_star": 3, "1_star": 6}},
        "customers_say": {"summary": "Customers love the sparkle and great value for the price.", "is_ai_generated": True, "aspects": []},
        "reviews": [],
        "count": 0,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/lookup": {
        "identifier": "0194253408352",
        "products": [{"asin": "B0BDHWDR12", "title": "Apple AirPods Pro (2nd Generation)", "price": {"amount": 189.99, "currency": "USD"}}],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/products/search-by-image": {
        "image": "https://m.media-amazon.com/images/I/61n6j7tPrvL._AC_SL1500_.jpg",
        "products": [
            {"asin": "B07QSFHT27", "title": "PAVOI 14K Gold Plated Necklace", "price": {"amount": 13.45, "currency": "USD"}, "rating": {"average": 4.4, "count": 19489}}
        ],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/search": {
        "count": 1000,
        "per_page": 16,
        "current_page": 1,
        "total_pages": 20,
        "next": "http://localhost:8000/search?query=raspberry+pi&country=US&page=2",
        "previous": None,
        "query": "raspberry pi",
        "products": [
            {
                "position": 1,
                "asin": "B0CRSNCJ6Y",
                "title": "Raspberry Pi 5 8GB",
                "link": "https://www.amazon.com/dp/B0CRSNCJ6Y",
                "price": {"amount": 89.95, "currency": "USD"},
                "rating": {"average": 4.7, "count": 1240},
                "is_prime": True,
                "image": "https://m.media-amazon.com/images/I/71example.jpg",
            }
        ],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/search/autocomplete": {
        "query": "laptop",
        "suggestions": [{"value": "laptop", "category": None}, {"value": "laptop stand", "category": None}],
        "count": 2,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/categories": {
        "categories": [{"id": "electronics", "name": "Electronics"}, {"id": "fashion", "name": "Clothing, Shoes & Jewelry"}],
        "count": 2,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/categories/tree": {
        "node_id": "172282",
        "name": "Electronics",
        "parents": [],
        "children": [{"node_id": "541966", "name": "Computers & Accessories"}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/categories/products": {
        "count": 1000,
        "per_page": 24,
        "current_page": 1,
        "total_pages": 20,
        "node_id": "172282",
        "products": [{"asin": "B09V3KXJPB", "title": "Example Electronics Item", "price": {"amount": 49.99, "currency": "USD"}}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/best-sellers": {
        "count": 100,
        "per_page": 50,
        "current_page": 1,
        "total_pages": 2,
        "list_type": "best_sellers",
        "category": "electronics",
        "products": [{"rank": 1, "asin": "B09V3KXJPB", "title": "Top Electronics Item", "price": {"amount": 29.99, "currency": "USD"}}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/best-sellers/categories": {
        "category": "",
        "categories": [{"name": "Electronics", "slug": "electronics", "link": "https://www.amazon.com/gp/bestsellers/electronics"}],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/deals": {
        "count": 200,
        "per_page": 30,
        "current_page": 1,
        "total_pages": 7,
        "deals": [{"asin": "B09V3KXJPB", "title": "Limited Time Deal Item", "price": {"amount": 19.99, "currency": "USD", "list_price": 39.99, "savings_percent": 50}}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/sellers/details": {
        "seller_id": "A1H1EU8178QTRH",
        "name": "PAVOI Jewelry",
        "rating": {"average": 4.0, "positive_percent": 74, "count": 50373},
        "business_name": "PAVOI LLC",
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/sellers/feedback": {
        "count": 50373,
        "per_page": 5,
        "current_page": 1,
        "total_pages": 1000,
        "seller_id": "A1H1EU8178QTRH",
        "feedback": [{"rating": 5, "text": "Fast shipping and great quality!", "author": "Jane D.", "date": "2026-12-01"}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/sellers/products": {
        "count": 120,
        "per_page": 16,
        "current_page": 1,
        "total_pages": 8,
        "seller_id": "A1H1EU8178QTRH",
        "products": [{"asin": "B07QSFHT27", "title": "PAVOI Gold Necklace", "price": {"amount": 13.45, "currency": "USD"}}],
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/influencers/details": {
        "influencer": "shop",
        "name": "Amazon Influencer Storefront",
        "link": "https://www.amazon.com/shop/shop",
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/influencers/posts": {
        "influencer": "shop",
        "posts": [{"id": "1N84PQ3CI4NW0", "title": "Favorite Finds", "type": "list"}],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/influencers/posts/products": {
        "post": "1N84PQ3CI4NW0",
        "products": [{"asin": "B07QSFHT27", "title": "PAVOI Gold Necklace", "price": {"amount": 13.45, "currency": "USD"}}],
        "count": 1,
        "country": "US",
        "domain": "www.amazon.com",
    },
    "/scrape": {
        "page_type": "product",
        "url": "https://www.amazon.com/dp/B07QSFHT27",
        "country": "US",
        "asin": "B07QSFHT27",
        "title": "PAVOI Gold Necklace for Women",
        "price": {"amount": 13.45, "currency": "USD"},
        "availability": {"text": "In Stock", "is_in_stock": True},
    },
}


def _describe_field(name, field):
    param_name = field.data_key or name
    info = {
        "name": param_name,
        "required": bool(field.required),
        "default": None if field.load_default is missing else field.load_default,
        "description": field.metadata.get("description") or FIELD_HINTS.get(param_name) or "",
        "type": "string",
        "choices": None,
        "min": None,
        "max": None,
    }

    if isinstance(field, schemas.CountryField):
        info["type"] = "choice"
        choices = list(sites.COUNTRIES)
        for v in field.validators:
            if isinstance(v, validate.OneOf):
                choices = list(v.choices)
        info["choices"] = choices
    elif isinstance(field, ChoiceField):
        info["type"] = "choice"
        info["choices"] = list(field.choices)
    elif isinstance(field, Flag):
        info["type"] = "boolean"
    elif isinstance(field, ma_fields.Integer):
        info["type"] = "integer"
    elif isinstance(field, ma_fields.Float):
        info["type"] = "number"

    for v in field.validators:
        if isinstance(v, validate.Range):
            info["min"] = v.min
            info["max"] = v.max

    return info


def build_spec(endpoints):
    """Build JSON-serializable spec of all mounted endpoints from routes.ENDPOINTS."""
    items = []
    for path, schema_cls, _impl, paginated in endpoints:
        meta = ENDPOINT_META.get(path, {})
        schema = schema_cls()
        params = [_describe_field(name, field) for name, field in schema.fields.items()]
        # Required parameters first, then optional in definition order
        params.sort(key=lambda p: (not p["required"],))
        items.append({
            "path": path,
            "method": "GET",
            "group": meta.get("group", "Other"),
            "title": meta.get("title", path),
            "summary": meta.get("summary", ""),
            "paginated": bool(paginated),
            "examples": meta.get("examples", {}),
            "sample_response": SAMPLE_RESPONSES.get(path),
            "params": params,
        })
    return {
        "title": "Amazon Scraper API",
        "version": "local",
        "countries": list(sites.COUNTRIES),
        "endpoints": items,
    }


DOCS_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Amazon Scraper — Local API Docs &amp; Playground</title>
<style>
  :root {
    --bg: #0f1117;
    --panel: #161922;
    --panel-2: #1d212d;
    --border: #2a3040;
    --text: #e6e9f2;
    --muted: #939bb0;
    --accent: #ff9900;
    --accent-soft: rgba(255, 153, 0, 0.14);
    --green: #34d399;
    --red: #f87171;
    --blue: #60a5fa;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; height: 100%; background: var(--bg); color: var(--text); font-family: var(--sans); font-size: 14px; }
  .layout { display: grid; grid-template-columns: 290px 1fr; height: 100vh; }
  .sidebar { background: var(--panel); border-right: 1px solid var(--border); display: flex; flex-direction: column; overflow: hidden; }
  .brand { padding: 16px 18px; border-bottom: 1px solid var(--border); }
  .brand h1 { margin: 0; font-size: 16px; display: flex; align-items: center; gap: 8px; }
  .brand .badge { font-size: 11px; background: var(--accent-soft); color: var(--accent); padding: 2px 7px; border-radius: 999px; font-weight: 600; }
  .brand p { margin: 6px 0 0; font-size: 12px; color: var(--muted); }
  .filter-box { padding: 10px 14px; border-bottom: 1px solid var(--border); }
  .filter-box input { width: 100%; padding: 8px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--bg); color: var(--text); outline: none; font-size: 13px; }
  .filter-box input:focus { border-color: var(--accent); }
  .nav { overflow-y: auto; padding: 8px 10px 24px; flex: 1; }
  .group-title { font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); padding: 12px 8px 6px; font-weight: 700; }
  .nav-item { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-radius: 6px; cursor: pointer; color: var(--text); margin-bottom: 2px; border: 1px solid transparent; }
  .nav-item:hover { background: var(--panel-2); }
  .nav-item.active { background: var(--accent-soft); border-color: rgba(255, 153, 0, 0.35); }
  .method-tag { font-family: var(--mono); font-size: 10px; font-weight: 700; color: var(--green); background: rgba(52, 211, 153, 0.12); padding: 2px 5px; border-radius: 4px; flex-shrink: 0; }
  .nav-text { overflow: hidden; }
  .nav-name { font-size: 13px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nav-path { font-family: var(--mono); font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .main { overflow-y: auto; padding: 24px 28px 60px; }
  .header-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
  .ep-title { margin: 0; font-size: 22px; }
  .ep-path-bar { display: inline-flex; align-items: center; gap: 8px; margin-top: 8px; background: var(--panel); border: 1px solid var(--border); padding: 6px 10px; border-radius: 6px; font-family: var(--mono); font-size: 13px; }
  .ep-summary { color: var(--muted); margin: 10px 0 0; line-height: 1.5; max-width: 780px; }
  .pill { font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); color: var(--muted); }
  .pill.paged { color: var(--blue); border-color: rgba(96, 165, 250, 0.35); background: rgba(96, 165, 250, 0.08); }

  .grid { display: grid; grid-template-columns: minmax(340px, 460px) 1fr; gap: 20px; margin-top: 22px; align-items: start; }
  @media (max-width: 1080px) { .grid { grid-template-columns: 1fr; } }
  @media (max-width: 760px) { .layout { grid-template-columns: 1fr; } .sidebar { height: auto; max-height: 40vh; } }

  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
  .card-head { padding: 12px 16px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .card-head h2 { margin: 0; font-size: 14px; font-weight: 600; }
  .card-body { padding: 16px; }

  .param-row { margin-bottom: 14px; }
  .param-row:last-child { margin-bottom: 0; }
  .param-label { display: flex; align-items: center; gap: 6px; margin-bottom: 5px; font-family: var(--mono); font-size: 12.5px; }
  .req-badge { font-family: var(--sans); font-size: 10px; font-weight: 700; text-transform: uppercase; color: var(--red); background: rgba(248, 113, 113, 0.14); padding: 1px 6px; border-radius: 4px; }
  .type-badge { font-family: var(--sans); font-size: 10px; color: var(--muted); background: var(--panel-2); padding: 1px 6px; border-radius: 4px; }
  .param-input { width: 100%; padding: 8px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 13px; font-family: var(--mono); outline: none; }
  .param-input:focus { border-color: var(--accent); }
  .param-hint { font-size: 11.5px; color: var(--muted); margin-top: 4px; line-height: 1.35; }

  .btn-row { display: flex; gap: 8px; flex-wrap: wrap; }
  button { cursor: pointer; border: 1px solid var(--border); background: var(--panel-2); color: var(--text); padding: 7px 12px; border-radius: 6px; font-size: 12.5px; font-weight: 500; transition: 0.12s; }
  button:hover { border-color: #48526c; }
  button.primary { background: var(--accent); color: #111; border-color: var(--accent); font-weight: 700; padding: 9px 16px; font-size: 13px; }
  button.primary:hover { filter: brightness(1.06); }
  button.primary:disabled { opacity: 0.55; cursor: wait; }

  .code-box { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; font-family: var(--mono); font-size: 12px; white-space: pre-wrap; word-break: break-all; color: #cbd5e1; margin: 0; }
  .section-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); font-weight: 700; margin: 14px 0 6px; display: flex; align-items: center; justify-content: space-between; }
  .section-label:first-child { margin-top: 0; }

  .status-bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; }
  .status-pill { font-family: var(--mono); font-weight: 700; padding: 2px 8px; border-radius: 4px; font-size: 11px; }
  .status-ok { background: rgba(52, 211, 153, 0.16); color: var(--green); }
  .status-warn { background: rgba(251, 191, 36, 0.18); color: #fbbf24; }
  .status-err { background: rgba(248, 113, 113, 0.16); color: var(--red); }

  .cluster-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; margin-bottom: 20px; overflow: hidden; }
  .node-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 12px; padding: 14px 16px; }
  .node-box { background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 6px; }
  .node-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .node-name { font-family: var(--mono); font-size: 12px; font-weight: 700; word-break: break-all; }
  .node-meta { font-size: 11.5px; color: var(--muted); display: flex; gap: 10px; flex-wrap: wrap; }
  .node-err { font-family: var(--mono); font-size: 11px; color: var(--red); background: rgba(248, 113, 113, 0.08); padding: 5px 7px; border-radius: 5px; word-break: break-word; }
  .node-actions { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 4px; }
  .node-test-out { font-family: var(--mono); font-size: 11px; word-break: break-word; }

  .response-pre { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 14px; font-family: var(--mono); font-size: 12.5px; line-height: 1.5; max-height: 62vh; overflow: auto; margin: 0; white-space: pre; }
  .tab-bar { display: inline-flex; gap: 6px; }
  .tab-btn { padding: 4px 10px; font-size: 11.5px; border-radius: 5px; background: var(--panel-2); color: var(--muted); border: 1px solid var(--border); }
  .tab-btn.active { background: var(--accent-soft); color: var(--accent); border-color: rgba(255, 153, 0, 0.4); font-weight: 700; }
  .j-key { color: #93c5fd; }
  .j-str { color: #86efac; }
  .j-num { color: #fbbf24; }
  .j-bool { color: #f472b6; }
  .j-null { color: #94a3b8; }
</style>
</head>
<body>
<div class="layout">
  <aside class="sidebar">
    <div class="brand">
      <h1>Amazon Scraper <span class="badge">LOCAL</span></h1>
      <p id="ep-count">Loading endpoints…</p>
    </div>
    <div class="filter-box">
      <input id="filter" type="text" placeholder="Filter endpoints (e.g. price, bulk, search)…" />
    </div>
    <nav id="nav" class="nav"></nav>
  </aside>

  <main class="main">
    <div id="cluster-panel"></div>
    <div id="main"><p style="color: var(--muted)">Loading API specification…</p></div>
  </main>
</div>

<script>
let SPEC = null;
let ACTIVE = null;
let LAST_JSON = "";
let EXAMPLE_JSON = "";
let ACTIVE_TAB = "example";

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightJson(text) {
  const safe = escHtml(text);
  return safe.replace(
    /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
    (match) => {
      if (/^"/.test(match)) {
        return /:$/.test(match) ? `<span class="j-key">${match}</span>` : `<span class="j-str">${match}</span>`;
      }
      if (/true|false/.test(match)) return `<span class="j-bool">${match}</span>`;
      if (/null/.test(match)) return `<span class="j-null">${match}</span>`;
      return `<span class="j-num">${match}</span>`;
    }
  );
}

function renderNav(filterText = "") {
  const nav = document.getElementById("nav");
  const q = filterText.trim().toLowerCase();
  const groups = new Map();
  for (const ep of SPEC.endpoints) {
    const hay = `${ep.title} ${ep.path} ${ep.summary} ${ep.group}`.toLowerCase();
    if (q && !hay.includes(q)) continue;
    if (!groups.has(ep.group)) groups.set(ep.group, []);
    groups.get(ep.group).push(ep);
  }
  nav.innerHTML = "";
  for (const [group, eps] of groups.entries()) {
    const gt = document.createElement("div");
    gt.className = "group-title";
    gt.textContent = group;
    nav.appendChild(gt);
    for (const ep of eps) {
      const el = document.createElement("div");
      el.className = "nav-item" + (ACTIVE && ACTIVE.path === ep.path ? " active" : "");
      el.innerHTML = `
        <span class="method-tag">${ep.method}</span>
        <div class="nav-text">
          <div class="nav-name">${escHtml(ep.title)}</div>
          <div class="nav-path">${escHtml(ep.path)}</div>
        </div>`;
      el.onclick = () => selectEndpoint(ep);
      nav.appendChild(el);
    }
  }
}

function currentParams() {
  const out = {};
  for (const p of ACTIVE.params) {
    const el = document.getElementById("p_" + p.name);
    if (!el) continue;
    const val = el.value.trim();
    if (val !== "") out[p.name] = val;
  }
  return out;
}

function buildUrl() {
  const params = new URLSearchParams(currentParams());
  const qs = params.toString();
  return `${window.location.origin}${ACTIVE.path}${qs ? "?" + qs : ""}`;
}

function updateSnippets() {
  const url = buildUrl();
  document.getElementById("preview-url").textContent = url;
  document.getElementById("preview-curl").textContent = `curl "${url}"`;
}

function fillExamples() {
  const ex = ACTIVE.examples || {};
  for (const p of ACTIVE.params) {
    const el = document.getElementById("p_" + p.name);
    if (!el) continue;
    if (ex[p.name] !== undefined && ex[p.name] !== null) {
      el.value = String(ex[p.name]);
    } else {
      el.value = "";
    }
  }
  updateSnippets();
}

function clearForm() {
  for (const p of ACTIVE.params) {
    const el = document.getElementById("p_" + p.name);
    if (el) el.value = "";
  }
  updateSnippets();
}

function setResponseTab(tab) {
  ACTIVE_TAB = tab;
  const exBtn = document.getElementById("tab-example");
  const liveBtn = document.getElementById("tab-live");
  const outEl = document.getElementById("response-out");
  if (!exBtn || !liveBtn || !outEl) return;
  exBtn.classList.toggle("active", tab === "example");
  liveBtn.classList.toggle("active", tab === "live");
  if (tab === "example") {
    outEl.style.color = "";
    outEl.innerHTML = EXAMPLE_JSON ? highlightJson(EXAMPLE_JSON) : '<span style="color: var(--muted)">No example available.</span>';
  } else {
    if (LAST_JSON) {
      outEl.style.color = "";
      outEl.innerHTML = highlightJson(LAST_JSON);
    } else {
      outEl.style.color = "var(--muted)";
      outEl.textContent = 'No live response yet. Click "Send Request" to fetch live data.';
    }
  }
}

async function sendRequest() {
  const btn = document.getElementById("send-btn");
  const statusBar = document.getElementById("status-bar");
  const outEl = document.getElementById("response-out");
  const url = buildUrl();

  setResponseTab("live");
  btn.disabled = true;
  btn.textContent = "Fetching from Amazon…";
  statusBar.innerHTML = `<span style="color: var(--muted)">Requesting…</span>`;
  outEl.style.color = "var(--muted)";
  outEl.textContent = "Waiting for response…";
  LAST_JSON = "";

  const t0 = performance.now();
  try {
    const resp = await fetch(url);
    const elapsed = Math.round(performance.now() - t0);
    const raw = await resp.text();
    let formatted = raw;
    try {
      formatted = JSON.stringify(JSON.parse(raw), null, 2);
    } catch (_) {}
    LAST_JSON = formatted;
    const kb = (new Blob([raw]).size / 1024).toFixed(1);
    const okClass = resp.ok ? "status-ok" : "status-err";
    const xCache = resp.headers.get("X-Cache");
    const xServedBy = resp.headers.get("X-Served-By");
    const cacheBadge = xCache === "HIT"
      ? `<span class="status-pill status-ok">CACHE HIT</span>`
      : (xCache === "MISS" ? `<span class="pill paged">LIVE</span>` : "");
    const nodeBadge = xServedBy ? `<span class="pill">${escHtml(xServedBy)}</span>` : "";
    statusBar.innerHTML = `
      <span class="status-pill ${okClass}">${resp.status} ${escHtml(resp.statusText || "")}</span>
      ${cacheBadge}
      ${nodeBadge}
      <span style="color: var(--muted)">${elapsed} ms</span>
      <span style="color: var(--muted)">${kb} KB</span>`;
    outEl.style.color = "";
    outEl.innerHTML = highlightJson(formatted);
  } catch (err) {
    statusBar.innerHTML = `<span class="status-pill status-err">NETWORK ERROR</span>`;
    outEl.textContent = String(err);
  } finally {
    btn.disabled = false;
    btn.textContent = "Send Request";
  }
}

function copyText(text, btn) {
  navigator.clipboard.writeText(text).then(() => {
    const old = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => (btn.textContent = old), 1200);
  });
}

function renderInput(p) {
  const id = "p_" + p.name;
  if (p.type === "choice" && p.choices) {
    const opts = [`<option value="">-- default${p.default !== null ? ` (${escHtml(p.default)})` : " (none)"} --</option>`]
      .concat(p.choices.map((c) => `<option value="${escHtml(c)}">${escHtml(c)}</option>`))
      .join("");
    return `<select id="${id}" class="param-input">${opts}</select>`;
  }
  if (p.type === "boolean") {
    return `<select id="${id}" class="param-input">
      <option value="">-- default${p.default !== null ? ` (${p.default})` : " (none)"} --</option>
      <option value="true">true</option>
      <option value="false">false</option>
    </select>`;
  }
  const inputType = p.type === "integer" || p.type === "number" ? "number" : "text";
  const step = p.type === "number" ? 'step="any"' : "";
  const placeholder = p.default !== null ? `default: ${p.default}` : (p.required ? "required" : "optional");
  return `<input id="${id}" class="param-input" type="${inputType}" ${step} placeholder="${escHtml(placeholder)}" />`;
}

function selectEndpoint(ep) {
  ACTIVE = ep;
  window.location.hash = ep.path;
  renderNav(document.getElementById("filter").value);

  const paramsHtml = ep.params.map((p) => {
    const rangeTxt = (p.min !== null || p.max !== null)
      ? `Range: ${p.min ?? "…"} – ${p.max ?? "…"}`
      : "";
    const hint = [p.description, rangeTxt].filter(Boolean).join(" · ");
    return `
      <div class="param-row">
        <label class="param-label" for="p_${escHtml(p.name)}">
          <span>${escHtml(p.name)}</span>
          ${p.required ? '<span class="req-badge">required</span>' : ""}
          <span class="type-badge">${escHtml(p.type)}</span>
        </label>
        ${renderInput(p)}
        ${hint ? `<div class="param-hint">${escHtml(hint)}</div>` : ""}
      </div>`;
  }).join("");

  document.getElementById("main").innerHTML = `
    <div class="header-row">
      <div>
        <h2 class="ep-title">${escHtml(ep.title)}</h2>
        <div class="ep-path-bar">
          <span class="method-tag">${ep.method}</span>
          <span>${escHtml(ep.path)}</span>
          ${ep.paginated ? '<span class="pill paged">Paginated</span>' : ""}
        </div>
        <p class="ep-summary">${escHtml(ep.summary)}</p>
      </div>
    </div>

    <div class="grid">
      <section class="card">
        <div class="card-head">
          <h2>Query Parameters (${ep.params.length})</h2>
          <div class="btn-row">
            <button type="button" id="fill-btn">Fill Example</button>
            <button type="button" id="clear-btn">Clear</button>
          </div>
        </div>
        <div class="card-body">
          <form id="param-form">
            ${paramsHtml || '<p style="color: var(--muted); margin: 0;">No parameters required.</p>'}
            <div style="margin-top: 18px;">
              <button type="submit" id="send-btn" class="primary">Send Request</button>
            </div>
          </form>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <h2>Request &amp; Live Response</h2>
          <div id="status-bar" class="status-bar">
            <span style="color: var(--muted)">Click "Send Request" to test live</span>
          </div>
        </div>
        <div class="card-body">
          <div class="section-label">
            <span>Request URL</span>
            <button type="button" id="copy-url-btn">Copy URL</button>
          </div>
          <pre id="preview-url" class="code-box"></pre>

          <div class="section-label">
            <span>cURL</span>
            <button type="button" id="copy-curl-btn">Copy cURL</button>
          </div>
          <pre id="preview-curl" class="code-box"></pre>

          <div class="section-label">
            <div class="tab-bar">
              <button type="button" id="tab-example" class="tab-btn active">Example Response</button>
              <button type="button" id="tab-live" class="tab-btn">Live Response</button>
            </div>
            <button type="button" id="copy-json-btn">Copy JSON</button>
          </div>
          <pre id="response-out" class="response-pre"></pre>
        </div>
      </section>
    </div>
  `;

  LAST_JSON = "";
  EXAMPLE_JSON = ep.sample_response ? JSON.stringify(ep.sample_response, null, 2) : "";

  document.getElementById("fill-btn").onclick = fillExamples;
  document.getElementById("clear-btn").onclick = clearForm;
  document.getElementById("param-form").onsubmit = (e) => { e.preventDefault(); sendRequest(); };
  document.getElementById("copy-url-btn").onclick = (e) => copyText(buildUrl(), e.target);
  document.getElementById("copy-curl-btn").onclick = (e) => copyText(`curl "${buildUrl()}"`, e.target);
  document.getElementById("copy-json-btn").onclick = (e) => copyText((ACTIVE_TAB === "live" ? LAST_JSON : EXAMPLE_JSON) || "", e.target);
  document.getElementById("tab-example").onclick = () => setResponseTab("example");
  document.getElementById("tab-live").onclick = () => setResponseTab("live");

  for (const p of ep.params) {
    const el = document.getElementById("p_" + p.name);
    if (el) el.addEventListener("input", updateSnippets);
    if (el) el.addEventListener("change", updateSnippets);
  }

  fillExamples();
  setResponseTab("example");
}

function stateBadge(state, cd) {
  if (state === "healthy") return `<span class="status-pill status-ok">HEALTHY</span>`;
  if (state === "cooldown") return `<span class="status-pill status-warn">COOLDOWN (${Math.ceil(cd || 0)}s)</span>`;
  return `<span class="status-pill status-err">OFFLINE</span>`;
}

async function testNodeTarget(target, btn, outEl) {
  btn.disabled = true;
  btn.textContent = "Testing…";
  outEl.style.color = "var(--muted)";
  outEl.textContent = "Checking Amazon live…";
  try {
    const resp = await fetch(`/health/test-node?target=${encodeURIComponent(target)}&product=B07QSFHT27`);
    const data = await resp.json();
    if (data.ok) {
      outEl.style.color = "var(--green)";
      const priceTxt = data.price !== null && data.price !== undefined ? `$${data.price}` : "N/A";
      outEl.textContent = `OK · ${priceTxt} · ${data.stock || "OK"} · ${data.latency_ms} ms`;
    } else {
      outEl.style.color = "var(--red)";
      outEl.textContent = `ERR (${data.latency_ms || 0} ms): ${data.error || "Failed"}`;
    }
  } catch (err) {
    outEl.style.color = "var(--red)";
    outEl.textContent = `ERR: ${err}`;
  } finally {
    btn.disabled = false;
    btn.textContent = btn.dataset.origLabel || "Test Amazon";
  }
}

async function loadClusterStatus() {
  const panel = document.getElementById("cluster-panel");
  if (!panel) return;
  panel.innerHTML = `<div class="cluster-card"><div class="card-head"><h2>Server &amp; Worker Nodes Status</h2><span style="color: var(--muted); font-size: 12px;">Checking live health…</span></div></div>`;
  try {
    const resp = await fetch("/health");
    const h = await resp.json();
    const w = h.workers || {};
    const local = w.local || { state: "healthy", cooldown_remaining_s: 0, ok: 0, fail: 0, last_error: null, proxy_configured: false };
    const proxies = w.proxies || [];
    const nodes = w.nodes || [];

    const cards = [];
    // 1. cPanel Direct IP card (always tests direct without proxy)
    cards.push({
      target: "direct",
      btnLabel: "Test Direct IP",
      label: "cPanel / Main Server",
      state: local.state || "healthy",
      rank: local.priority_rank || null,
      cd: local.cooldown_remaining_s || 0,
      meta: [
        local.proxy_configured ? `Egress: ${proxies.length} Proxy` : "Egress: Direct IP",
        local.amazon_latency_ms ? `Amazon: ${local.amazon_latency_ms}ms` : "Amazon: not tested",
        `OK: ${local.ok || 0} / Fail: ${local.fail || 0}`,
      ],
      err: local.last_error,
    });

    // 2. Individual Proxy cards (one per configured AMAZON_PROXY)
    for (const p of proxies) {
      cards.push({
        target: p.id,
        btnLabel: "Test Proxy",
        label: p.label,
        state: "healthy",
        rank: null,
        cd: 0,
        meta: ["cPanel Egress Proxy"],
        err: null,
      });
    }

    // 3. Worker Node cards (node1, node2, node3, ...)
    for (const n of nodes) {
      cards.push({
        target: n.url,
        btnLabel: "Test Node",
        label: n.url.replace(/^https?:\/\//, ""),
        state: n.state || "offline",
        rank: n.priority_rank || null,
        cd: n.cooldown_remaining_s || 0,
        meta: [
          n.amazon_latency_ms ? `Amazon: ${n.amazon_latency_ms}ms` : (n.latency_ms ? `Ping: ${n.latency_ms}ms` : "No ping"),
          `OK: ${n.ok || 0} / Fail: ${n.fail || 0}`,
        ],
        err: n.last_error,
      });
    }

    const lastChk = w.last_amazon_check_ago_s !== null && w.last_amazon_check_ago_s !== undefined
      ? `last check ${Math.round(w.last_amazon_check_ago_s)}s ago`
      : "not yet checked";
    const summaryTxt = w.enabled
      ? `${w.online_count || 0}/${w.total_count || 0} workers online · fastest-healthy-first · ${lastChk}`
      : `Single-server mode · ${lastChk}`;

    panel.innerHTML = `
      <section class="cluster-card">
        <div class="card-head">
          <h2>Server &amp; Worker Nodes Status <span style="font-weight: 400; color: var(--muted); font-size: 12px; margin-left: 8px;">${escHtml(summaryTxt)}</span></h2>
          <div class="btn-row">
            <button type="button" id="check-all-btn" class="primary" style="padding: 6px 12px; font-size: 12px;">Run Full Amazon Check</button>
            <button type="button" id="refresh-cluster-btn">Refresh Status</button>
          </div>
        </div>
        <div class="node-grid">
          ${cards.map((c, idx) => `
            <div class="node-box">
              <div class="node-top">
                <span class="node-name">${c.rank ? `<span class="pill paged" style="margin-right:6px;">#${c.rank}${c.rank === 1 ? " Fastest" : ""}</span>` : ""}${escHtml(c.label)}</span>
                ${stateBadge(c.state, c.cd)}
              </div>
              <div class="node-meta">${c.meta.map((m) => `<span>${escHtml(m)}</span>`).join("")}</div>
              ${c.err ? `<div class="node-err">${escHtml(c.err)}</div>` : ""}
              <div class="node-actions">
                <button type="button" class="test-node-btn" data-idx="${idx}">${escHtml(c.btnLabel || "Test Amazon")}</button>
                <span id="node-test-out-${idx}" class="node-test-out"></span>
              </div>
            </div>
          `).join("")}
        </div>
      </section>
    `;

    document.getElementById("refresh-cluster-btn").onclick = loadClusterStatus;
    document.getElementById("check-all-btn").onclick = async (e) => {
      const b = e.target;
      b.disabled = true;
      b.textContent = "Checking all servers…";
      try {
        await fetch("/health/check-all");
      } finally {
        await loadClusterStatus();
      }
    };
    panel.querySelectorAll(".test-node-btn").forEach((btn) => {
      const idx = Number(btn.getAttribute("data-idx"));
      const card = cards[idx];
      btn.dataset.origLabel = card.btnLabel || "Test Amazon";
      const outEl = document.getElementById(`node-test-out-${idx}`);
      btn.onclick = () => testNodeTarget(card.target, btn, outEl);
    });
  } catch (err) {
    panel.innerHTML = `<div class="cluster-card"><div class="card-head"><h2>Server &amp; Worker Nodes Status</h2><span class="status-pill status-err">Failed to load /health</span></div></div>`;
  }
}

async function init() {
  loadClusterStatus();
  const resp = await fetch("/docs/spec.json");
  SPEC = await resp.json();
  document.getElementById("ep-count").textContent =
    `${SPEC.endpoints.length} endpoints · ${SPEC.countries.length} marketplaces`;
  document.getElementById("filter").addEventListener("input", (e) => renderNav(e.target.value));
  const hashPath = window.location.hash.slice(1);
  const initial = SPEC.endpoints.find((e) => e.path === hashPath) || SPEC.endpoints[0];
  selectEndpoint(initial);
}

init();
</script>
</body>
</html>
"""
