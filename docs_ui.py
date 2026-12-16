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
                    "title": "PAVOI Gold Necklace for Women, 14K Gold Plated 1.5CT CZ Solitaire Choker",
                    "description": "14K yellow gold plated sterling silver solitaire necklace...",
                    "bullets": ["14K gold plated brass with 1.5CT cubic zirconia", "16 inch chain with 2 inch extender"],
                    "aplus_description": "Crafted with 100% recycled materials (kept separate from main description)...",
                    "price": {"amount": 13.45, "currency": "USD", "list_price": 19.95, "savings_percent": 33},
                    "list_price": 19.95,
                    "has_buybox": True,
                    "available": True,
                    "is_in_stock": True,
                    "image": "https://m.media-amazon.com/images/I/61KPcuen7IL._AC_SL1500_.jpg",
                    "images": [
                        "https://m.media-amazon.com/images/I/61KPcuen7IL._AC_SL1500_.jpg",
                        "https://m.media-amazon.com/images/I/71abc12345L._AC_SL1500_.jpg",
                    ],
                    "rating": 4.4,
                    "review_count": 19489,
                    "rating_scope": "parent",
                    "weight": "0.35 Ounces",
                    "dimensions": "16 x 0.25 x 0.25 inches",
                    "price_fetched": True,
                },
                {
                    "asin": "B07QTFTCV2",
                    "attributes": {"Color": "White Gold", "Set name": "Round Cut"},
                    "is_current": False,
                    "title": "PAVOI White Gold Necklace for Women, 14K White Gold Plated 1.5CT CZ Choker",
                    "description": "14K white gold plated solitaire necklace...",
                    "bullets": ["14K white gold plated with 1.5CT cubic zirconia"],
                    "aplus_description": None,
                    "price": {"amount": 14.95, "currency": "USD", "list_price": None},
                    "list_price": None,
                    "has_buybox": True,
                    "available": True,
                    "is_in_stock": True,
                    "image": "https://m.media-amazon.com/images/I/61n6j7tPrvL._AC_SL1500_.jpg",
                    "images": ["https://m.media-amazon.com/images/I/61n6j7tPrvL._AC_SL1500_.jpg"],
                    "rating": 4.5,
                    "review_count": 19489,
                    "rating_scope": "parent",
                    "weight": "0.35 Ounces",
                    "dimensions": "16 x 0.25 x 0.25 inches",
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

  .cluster-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; margin-bottom: 18px; overflow: hidden; }
  .node-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; padding: 14px 16px; }
  .node-box { background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 13px; display: flex; flex-direction: column; gap: 7px; }
  .node-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .node-name { font-family: var(--mono); font-size: 12px; font-weight: 700; word-break: break-all; }
  .node-meta { font-size: 11.5px; color: var(--muted); display: flex; gap: 10px; flex-wrap: wrap; }
  .node-err { font-family: var(--mono); font-size: 11px; color: var(--red); background: rgba(248, 113, 113, 0.08); padding: 6px 8px; border-radius: 5px; word-break: break-word; }
  .node-actions { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 4px; }
  .node-test-out { font-family: var(--mono); font-size: 11px; word-break: break-word; }

  .menu-section { padding: 10px 10px 8px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 5px; }
  .menu-btn { display: flex; align-items: center; justify-content: space-between; width: 100%; text-align: left; padding: 9px 11px; border-radius: 7px; background: var(--panel-2); border: 1px solid var(--border); color: var(--text); font-size: 13px; font-weight: 600; cursor: pointer; }
  .menu-btn:hover { border-color: #48526c; }
  .menu-btn.active { background: var(--accent-soft); border-color: rgba(255, 153, 0, 0.45); color: var(--accent); }

  .kpi-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 14px; margin-bottom: 18px; }
  .kpi-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 15px 16px; }
  .kpi-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); font-weight: 700; }
  .kpi-val { font-size: 24px; font-weight: 800; margin-top: 6px; font-family: var(--mono); }
  .kpi-sub { font-size: 12px; color: var(--muted); margin-top: 4px; }

  .route-chain { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 14px 16px; }
  .route-step { background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 7px 11px; font-family: var(--mono); font-size: 12px; display: inline-flex; align-items: center; gap: 7px; }
  .route-arrow { color: var(--muted); font-weight: 700; }

  .req-table { width: 100%; border-collapse: collapse; font-size: 12px; font-family: var(--mono); }
  .req-table th, .req-table td { text-align: left; padding: 9px 14px; border-bottom: 1px solid var(--border); }
  .req-table th { color: var(--muted); font-family: var(--sans); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; background: var(--panel-2); }
  .req-table tr:last-child td { border-bottom: none; }

  .response-pre { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 14px; font-family: var(--mono); font-size: 12.5px; line-height: 1.5; max-height: 62vh; overflow: auto; margin: 0; white-space: pre; }
  .tab-bar { display: inline-flex; gap: 6px; }
  .tab-btn { padding: 4px 10px; font-size: 11.5px; border-radius: 5px; background: var(--panel-2); color: var(--muted); border: 1px solid var(--border); }
  .tab-btn.active { background: var(--accent-soft); color: var(--accent); border-color: rgba(255, 153, 0, 0.4); font-weight: 700; }
  .j-key { color: #93c5fd; }
  .j-str { color: #86efac; }
  .j-num { color: #fbbf24; }
  .j-bool { color: #f472b6; }
  .j-null { color: #94a3b8; }
  .auth-card { max-width: 440px; margin: 40px auto; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 24px; }
  .auth-card h2 { margin: 0 0 6px; font-size: 18px; }
  .auth-card p { margin: 0 0 18px; color: var(--muted); font-size: 13px; }
  .field-row { margin-bottom: 12px; }
  .field-row label { display: block; font-size: 12px; font-weight: 600; color: var(--muted); margin-bottom: 5px; }
  .field-row input, .field-row select { width: 100%; background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 9px 11px; border-radius: 6px; font-size: 13px; outline: none; }
  .field-row input:focus { border-color: var(--accent); }
  .list-item { display: flex; align-items: center; justify-content: space-between; gap: 8px; background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 8px 10px; margin-bottom: 8px; font-family: var(--mono); font-size: 12px; }
  .list-item .btn-row button { padding: 4px 8px; font-size: 11.5px; white-space: nowrap; }
  .add-row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
  .add-row input { flex: 1; min-width: 140px; background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 8px 10px; border-radius: 6px; font-size: 12.5px; font-family: var(--mono); outline: none; }
  .add-row input:focus { border-color: var(--accent); }
  .admin-two-col { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }
  .admin-two-col .cluster-card { margin-bottom: 0; }
  @media (max-width: 1100px) { .admin-two-col { grid-template-columns: 1fr; } }
  .btn-danger { background: rgba(239, 68, 68, 0.14); color: #fca5a5; border-color: rgba(239, 68, 68, 0.35); }
  .btn-danger:hover { background: rgba(239, 68, 68, 0.25); }
  .settings-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
  .toast-msg { padding: 10px 14px; border-radius: 7px; font-size: 13px; margin-bottom: 14px; display: none; }
  .toast-ok { background: rgba(34, 197, 94, 0.14); color: #86efac; border: 1px solid rgba(34, 197, 94, 0.3); }
  .toast-err { background: rgba(239, 68, 68, 0.14); color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.3); }
  .modal-backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.65); display: none; align-items: center; justify-content: center; z-index: 999; padding: 16px; }
  .modal-box { width: 100%; max-width: 480px; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 20px; box-shadow: 0 20px 50px rgba(0, 0, 0, 0.5); }
  .modal-box h3 { margin: 0 0 6px; font-size: 16px; }
  .modal-box p { margin: 0 0 14px; font-size: 12.5px; color: var(--muted); }
  .inspect-box { width: 100%; max-width: 920px; max-height: 88vh; display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: 0 24px 60px rgba(0, 0, 0, 0.65); }
  .inspect-head { padding: 14px 18px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; gap: 12px; background: var(--panel-2); }
  .inspect-body { padding: 16px 18px; overflow-y: auto; flex: 1; }
  .inspect-kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .inspect-kv-item { background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 9px 11px; }
  .inspect-kv-item .lbl { font-size: 10.5px; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); margin-bottom: 3px; }
  .inspect-kv-item .val { font-family: var(--mono); font-size: 12.5px; word-break: break-all; }
  .inspect-pre { background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 12px; font-family: var(--mono); font-size: 12px; line-height: 1.5; max-height: 46vh; overflow: auto; white-space: pre-wrap; word-break: break-word; margin: 0; }
  .logs-toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 14px; }
  .logs-toolbar input, .logs-toolbar select { background: var(--panel); border: 1px solid var(--border); color: var(--text); padding: 7px 10px; border-radius: 6px; font-size: 12.5px; outline: none; }
  .logs-toolbar input { flex: 1; min-width: 200px; }
  .pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 12px 16px; border-top: 1px solid var(--border); font-size: 12.5px; color: var(--muted); }
</style>
</head>
<body>
<div class="layout">
  <aside class="sidebar">
    <div class="brand">
      <h1>Amazon Scraper <span class="badge">LIVE</span></h1>
      <p id="ep-count">Loading endpoints…</p>
    </div>
    <div class="menu-section">
      <button type="button" id="menu-overview" class="menu-btn">
        <span>Overview Dashboard</span>
        <span class="pill paged" id="menu-online-badge">…</span>
      </button>
      <button type="button" id="menu-servers" class="menu-btn">
        <span>Servers &amp; Cooldowns</span>
        <span class="pill" id="menu-cd-badge">Test</span>
      </button>
      <button type="button" id="menu-logs" class="menu-btn">
        <span>Request Logs</span>
        <span class="pill" id="menu-logs-badge">All</span>
      </button>
      <button type="button" id="menu-settings" class="menu-btn">
        <span>Admin Settings</span>
        <span class="pill" id="menu-auth-badge">Auth</span>
      </button>
    </div>
    <div class="filter-box">
      <input id="filter" type="text" placeholder="Filter endpoints (e.g. price, bulk, search)…" />
    </div>
    <nav id="nav" class="nav"></nav>
  </aside>

  <main class="main">
    <div id="main"><p style="color: var(--muted)">Loading…</p></div>
  </main>
</div>

<div id="log-inspect-modal" class="modal-backdrop">
  <div class="inspect-box">
    <div class="inspect-head">
      <div>
        <strong id="li-title" style="font-size:15px;">Request Inspector</strong>
        <span id="li-sub" style="font-size:12px; color:var(--muted); margin-left:8px;"></span>
      </div>
      <div class="btn-row">
        <button type="button" id="li-copy-url">Copy URL</button>
        <button type="button" id="li-copy-body">Copy Response</button>
        <button type="button" id="li-close">Close</button>
      </div>
    </div>
    <div id="li-body" class="inspect-body">Loading…</div>
  </div>
</div>

<script>
let SPEC = null;
let ACTIVE = null;
let ACTIVE_VIEW = "overview"; // "overview" | "servers" | "endpoint"
let LAST_JSON = "";
let EXAMPLE_JSON = "";
let ACTIVE_TAB = "example";
let AUTO_REFRESH = true;
let REFRESH_TIMER = null;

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
  stopAutoRefresh();
  ACTIVE_VIEW = "endpoint";
  ACTIVE = ep;
  updateMenuHighlight();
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

function stopAutoRefresh() {
  if (REFRESH_TIMER) {
    clearInterval(REFRESH_TIMER);
    REFRESH_TIMER = null;
  }
}

function startAutoRefresh(fn) {
  stopAutoRefresh();
  if (AUTO_REFRESH) {
    REFRESH_TIMER = setInterval(fn, 10000);
  }
}

function updateMenuHighlight() {
  const mOv = document.getElementById("menu-overview");
  const mSv = document.getElementById("menu-servers");
  const mLg = document.getElementById("menu-logs");
  const mSt = document.getElementById("menu-settings");
  if (mOv) mOv.classList.toggle("active", ACTIVE_VIEW === "overview");
  if (mSv) mSv.classList.toggle("active", ACTIVE_VIEW === "servers");
  if (mLg) mLg.classList.toggle("active", ACTIVE_VIEW === "logs");
  if (mSt) mSt.classList.toggle("active", ACTIVE_VIEW === "settings");
}

function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}h ${m}m ${s}s`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function cdSpan(sec, prefix = "", suffix = "", doneText = "due now") {
  const secs = Math.max(0, Math.round(sec || 0));
  const until = Date.now() + secs * 1000;
  const txt = secs > 0 ? `${prefix}${fmtDuration(secs)}${suffix}` : doneText;
  return `<span class="live-cd" data-until="${until}" data-prefix="${escHtml(prefix)}" data-suffix="${escHtml(suffix)}" data-done="${escHtml(doneText)}">${escHtml(txt)}</span>`;
}

setInterval(() => {
  const now = Date.now();
  document.querySelectorAll(".live-cd").forEach((el) => {
    const until = Number(el.getAttribute("data-until") || "0");
    const rem = Math.max(0, Math.round((until - now) / 1000));
    const pre = el.getAttribute("data-prefix") || "";
    const suf = el.getAttribute("data-suffix") || "";
    const done = el.getAttribute("data-done") || "due now";
    el.textContent = rem > 0 ? `${pre}${fmtDuration(rem)}${suf}` : done;
  });
}, 1000);

function stateBadge(state, cd) {
  if (state === "healthy") return `<span class="status-pill status-ok">HEALTHY</span>`;
  if (state === "cooldown") return `<span class="status-pill status-warn">${cdSpan(cd, "COOLDOWN (", ")", "RECHECKING…")}</span>`;
  if (state === "untested") return `<span class="pill">UNTESTED</span>`;
  return `<span class="status-pill status-err">OFFLINE</span>`;
}

function updateSidebarBadges(w) {
  const ob = document.getElementById("menu-online-badge");
  const cb = document.getElementById("menu-cd-badge");
  if (!w) return;
  const totalServers = 1 + (w.total_count || 0);
  const onlineServers = ((w.local || {}).state === "healthy" ? 1 : 0) + (w.nodes || []).filter((n) => n.state === "healthy").length;
  const blockedCount = ((w.local || {}).state === "cooldown" ? 1 : 0) + (w.nodes || []).filter((n) => n.state === "cooldown").length;
  const offlineCount = (w.nodes || []).filter((n) => n.state === "offline").length;
  if (ob) ob.textContent = `${onlineServers}/${totalServers} OK`;
  if (cb) {
    if (blockedCount > 0 || offlineCount > 0) {
      cb.textContent = `${blockedCount} CD · ${offlineCount} OFF`;
      cb.style.color = "#fbbf24";
    } else {
      cb.textContent = "All OK";
      cb.style.color = "var(--green)";
    }
  }
}

async function testNodeTarget(target, btn, outEl, badgeEl, errEl) {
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
      const tryTxt = data.attempts && data.attempts > 1 ? ` (try ${data.attempts}/2)` : "";
      outEl.textContent = `OK · ${priceTxt} · ${data.stock || "OK"} · ${data.latency_ms} ms${tryTxt}`;
      if (badgeEl) badgeEl.innerHTML = stateBadge("healthy", 0);
      if (errEl) { errEl.style.display = "none"; errEl.textContent = ""; }
    } else {
      outEl.style.color = "var(--red)";
      const errTxt = data.error || "Failed";
      const tryTxt = data.attempts && data.attempts > 1 ? ` [${data.attempts} tries]` : "";
      outEl.textContent = `ERR (${data.latency_ms || 0} ms${tryTxt}): ${errTxt}`;
      const isOff = /ConnectionError|timed out|HTTP 52|HTTP 530/i.test(errTxt);
      if (badgeEl) badgeEl.innerHTML = stateBadge(isOff ? "offline" : "cooldown", target === "direct" || target.startsWith("proxy:") ? 1800 : 900);
      if (errEl) { errEl.style.display = ""; errEl.textContent = errTxt; }
    }
    fetch("/health").then((r) => r.json()).then((h) => {
      updateSidebarBadges(h.workers);
      const pxHead = document.getElementById("proxies-head");
      if (pxHead && h.workers && h.workers.proxies) {
        const px = h.workers.proxies;
        pxHead.textContent = `Configured Proxies (${px.filter((p) => p.state === "healthy").length}/${px.length} Healthy)`;
      }
    }).catch(() => {});
  } catch (err) {
    outEl.style.color = "var(--red)";
    outEl.textContent = `ERR: ${err}`;
  } finally {
    btn.disabled = false;
    btn.textContent = btn.dataset.origLabel || "Test Amazon";
  }
}

async function openOverviewView(silent = false) {
  ACTIVE_VIEW = "overview";
  ACTIVE = null;
  updateMenuHighlight();
  window.location.hash = "#overview";
  if (SPEC) renderNav(document.getElementById("filter").value);
  const main = document.getElementById("main");
  if (!silent) {
    main.innerHTML = `<p style="color: var(--muted)">Loading real-time overview dashboard…</p>`;
  }
  try {
    const resp = await fetch("/health/overview");
    const ov = await resp.json();
    const w = ov.workers || {};
    const req = ov.requests || {};
    const c = ov.cache || {};
    const local = w.local || {};
    const proxies = w.proxies || [];
    const nodes = w.nodes || [];
    const recent = ov.recent_requests || [];
    updateSidebarBadges(w);

    const healthyCount = (local.state === "healthy" ? 1 : 0) + nodes.filter((n) => n.state === "healthy").length;
    const cooldownCount = (local.state === "cooldown" ? 1 : 0) + nodes.filter((n) => n.state === "cooldown").length;
    const offlineCount = nodes.filter((n) => n.state === "offline").length;
    const totalServers = 1 + nodes.length;

    const proxyHealthy = proxies.filter((p) => p.state === "healthy").length;
    const proxyCd = proxies.filter((p) => p.state === "cooldown").length;
    const proxyOff = proxies.filter((p) => p.state === "offline").length;

    const routeOrder = w.route_order || [];
    const localViaProxy = local.egress_mode === "proxy";
    const localRouteLabel = localViaProxy ? "cPanel (via Proxy)" : "cPanel (local)";
    const localSpeedMs = local.egress_latency_ms || local.amazon_latency_ms;
    const nodeLabelOf = (url) => {
      const found = nodes.find((n) => n.url === url);
      const host = url.replace(/^https?:\/\//, "");
      return found && found.name ? `${found.name} (${host})` : host;
    };
    const fastestTarget = routeOrder[0] || "none";
    const fastestLabel = fastestTarget === "local" ? localRouteLabel : nodeLabelOf(fastestTarget);
    const fastestMs = fastestTarget === "local"
      ? localSpeedMs
      : ((nodes.find((n) => n.url === fastestTarget) || {}).amazon_latency_ms);

    const speedOf = (t) => {
      if (t === "local") return localSpeedMs ? `${localSpeedMs}ms` : "ready";
      const found = nodes.find((n) => n.url === t);
      return found && found.amazon_latency_ms ? `${found.amazon_latency_ms}ms` : "ready";
    };

    main.innerHTML = `
      <div class="header-row" style="margin-bottom: 18px;">
        <div>
          <h2 class="ep-title">Total Overview Dashboard</h2>
          <p class="ep-summary">Real-time cluster health, fastest-server routing order, cache hit rate &amp; live request log.</p>
        </div>
        <div class="btn-row">
          <button type="button" id="ov-auto-btn">${AUTO_REFRESH ? "Auto-Refresh: ON (10s)" : "Auto-Refresh: OFF"}</button>
          <button type="button" id="ov-check-btn" class="primary">Run Full Amazon Check</button>
          <button type="button" id="ov-refresh-btn">Refresh Now</button>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Healthy Servers</div>
          <div class="kpi-val" style="color: var(--green)">${healthyCount} / ${totalServers}</div>
          <div class="kpi-sub">${cooldownCount} in cooldown · ${offlineCount} offline</div>
        </div>
        ${proxies.length ? `
        <div class="kpi-card">
          <div class="kpi-label">Healthy Proxies</div>
          <div class="kpi-val" style="color: ${proxyHealthy > 0 ? "var(--green)" : "var(--red)"}">${proxyHealthy} / ${proxies.length}</div>
          <div class="kpi-sub">${proxyCd} cooldown · ${proxyOff} offline</div>
        </div>` : ""}
        <div class="kpi-card">
          <div class="kpi-label">#1 Fastest Active Server</div>
          <div class="kpi-val" style="font-size: 16px; color: var(--accent)">${escHtml(fastestLabel)}</div>
          <div class="kpi-sub">${fastestMs ? `Amazon speed: ${fastestMs} ms` : "Run Full Check to measure"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">API Requests (Session)</div>
          <div class="kpi-val">${req.total || 0}</div>
          <div class="kpi-sub">OK: ${req.ok || 0} · Err: ${req.error || 0} (${req.success_rate_percent ?? 100}%)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">SQLite Cache Performance</div>
          <div class="kpi-val" style="color: var(--blue)">${c.hit_rate_percent || 0}%</div>
          <div class="kpi-sub">${c.hits || 0} hits · ${c.misses || 0} misses · ${c.entries || 0} cached items</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Check Schedule &amp; Uptime</div>
          <div class="kpi-val">${fmtDuration(ov.uptime_seconds)}</div>
          <div class="kpi-sub">Last check: ${w.last_amazon_check_at ? escHtml(w.last_amazon_check_at.slice(11)) : "not yet"} · Next in: ${w.check_in_progress ? '<span style="color:#fbbf24;">Checking now…</span>' : (w.next_check_in_s !== undefined ? cdSpan(w.next_check_in_s, "", "", "Checking now…") : "—")}</div>
        </div>
      </div>

      <section class="cluster-card">
        <div class="card-head">
          <h2>Live Routing Priority Order (Servers: Fastest Healthy First)</h2>
          <button type="button" id="goto-servers-btn">Manage &amp; Test Servers →</button>
        </div>
        <div class="route-chain">
          ${routeOrder.length ? routeOrder.map((t, i) => `
            ${i > 0 ? '<span class="route-arrow">→</span>' : ""}
            <span class="route-step">
              <span class="pill paged">#${i + 1}</span>
              <span>${escHtml(t === "local" ? localRouteLabel : nodeLabelOf(t))}</span>
              <span style="color: var(--green)">${escHtml(speedOf(t))}</span>
            </span>
          `).join("") : '<span style="color: var(--red)">No healthy servers available right now (all offline or in cooldown).</span>'}
        </div>
      </section>

      ${proxies.length ? `
      <section class="cluster-card">
        <div class="card-head">
          <h2>Configured Proxies (${proxyHealthy}/${proxies.length} Healthy — Separate from Worker Nodes)</h2>
          <span style="font-size: 12px; color: var(--muted)">Used by cPanel egress; offline/blocked proxies are auto-skipped</span>
        </div>
        <div class="route-chain">
          ${proxies.map((p) => `
            <span class="route-step">
              <span>${escHtml(p.label)}</span>
              ${stateBadge(p.state || "untested", p.cooldown_remaining_s || 0)}
              ${p.latency_ms ? `<span style="color: var(--green)">${p.latency_ms}ms</span>` : ""}
            </span>
          `).join("")}
        </div>
      </section>` : ""}

      <section class="cluster-card">
        <div class="card-head">
          <h2>Recent Live Requests (Last ${recent.length})</h2>
          <button type="button" id="ov-all-logs-btn">View All Logs (Paginated) →</button>
        </div>
        <div style="overflow-x: auto;">
          ${recent.length ? `
            <table class="req-table">
              <thead><tr><th>Time</th><th>Endpoint</th><th>Status</th><th>Cache</th><th>Served By</th><th>Latency</th><th style="text-align:right;">Details</th></tr></thead>
              <tbody>
                ${recent.map((r) => `
                  <tr>
                    <td>${escHtml(r.time)}</td>
                    <td>${escHtml(r.path)}</td>
                    <td><span class="status-pill ${r.status < 400 ? "status-ok" : "status-err"}">${r.status}</span></td>
                    <td>${r.cache === "HIT" ? '<span class="status-pill status-ok">HIT</span>' : '<span class="pill paged">MISS</span>'}</td>
                    <td>${escHtml(String(r.served_by || "").replace(/^https?:\/\//, ""))}</td>
                    <td>${r.latency_ms} ms</td>
                    <td style="text-align:right;">${r.id ? `<button type="button" class="inspect-log-btn" data-id="${r.id}" style="padding:3px 9px; font-size:11.5px;">Inspect</button>` : '<span style="color:var(--muted); font-size:11px;">—</span>'}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          ` : '<p style="padding: 16px; margin: 0; color: var(--muted)">No API requests recorded yet since server start.</p>'}
        </div>
      </section>
    `;

    document.getElementById("ov-refresh-btn").onclick = () => openOverviewView(false);
    const allLogsBtn = document.getElementById("ov-all-logs-btn");
    if (allLogsBtn) allLogsBtn.onclick = () => openLogsView(1);
    main.querySelectorAll(".inspect-log-btn").forEach((b) => {
      b.onclick = () => openLogInspector(Number(b.getAttribute("data-id")));
    });
    document.getElementById("goto-servers-btn").onclick = () => openServersView();
    document.getElementById("ov-auto-btn").onclick = () => {
      AUTO_REFRESH = !AUTO_REFRESH;
      if (AUTO_REFRESH) startAutoRefresh(() => openOverviewView(true));
      else stopAutoRefresh();
      openOverviewView(true);
    };
    document.getElementById("ov-check-btn").onclick = async (e) => {
      const b = e.target;
      b.disabled = true;
      b.textContent = "Checking all servers…";
      try { await fetch("/health/check-all"); } finally { await openOverviewView(false); }
    };
    startAutoRefresh(() => openOverviewView(true));
  } catch (err) {
    main.innerHTML = `<div class="cluster-card"><div class="card-head"><h2>Overview Dashboard</h2><span class="status-pill status-err">Failed to load /health/overview</span></div></div>`;
  }
}

async function openServersView(silent = false) {
  ACTIVE_VIEW = "servers";
  ACTIVE = null;
  updateMenuHighlight();
  window.location.hash = "#servers";
  if (SPEC) renderNav(document.getElementById("filter").value);
  const main = document.getElementById("main");
  if (!silent) {
    main.innerHTML = `<p style="color: var(--muted)">Loading server, proxy &amp; cooldown status…</p>`;
  }
  try {
    const [resp, aResp] = await Promise.all([fetch("/health"), fetch("/admin/auth/status")]);
    const h = await resp.json();
    const auth = await aResp.json().catch(() => ({ authenticated: false }));
    const isAdmin = Boolean(auth && auth.authenticated);
    updateAuthBadge(auth);
    let adminSettings = null;
    if (isAdmin) {
      const stR = await fetch("/admin/settings").then((r) => r.json()).catch(() => null);
      if (stR && stR.ok) adminSettings = stR.settings;
    }
    const w = h.workers || {};
    const local = w.local || { state: "healthy", cooldown_remaining_s: 0, ok: 0, fail: 0, last_error: null, proxy_configured: false };
    const proxies = w.proxies || [];
    const nodes = w.nodes || [];
    updateSidebarBadges(w);

    const checkBusy = Boolean(w.check_in_progress);
    const nextFullS = w.next_check_in_s !== undefined ? w.next_check_in_s : (w.amazon_check_interval_s || 600);
    const nextPingS = w.next_ping_in_s !== undefined ? w.next_ping_in_s : (w.health_interval_s || 30);
    const fullCheckLabel = checkBusy
      ? `<span style="color:#fbbf24;">Checking now…</span>`
      : cdSpan(nextFullS, "", "", "Checking now…");

    const directCards = [
      {
        target: "direct",
        btnLabel: "Test Direct IP",
        label: "cPanel Direct IP (No Proxy)",
        state: local.state || "healthy",
        rank: local.egress_mode === "proxy" ? null : (local.priority_rank || null),
        cd: local.cooldown_remaining_s || 0,
        meta: [
          local.proxy_configured ? `Active egress: ${proxies.length} Proxy` : "Active egress: Direct IP",
          local.amazon_latency_ms ? `Amazon: ${local.amazon_latency_ms}ms` : "Amazon: not tested",
          `OK: ${local.ok || 0} / Fail: ${local.fail || 0}`,
          local.last_checked_at ? `Checked: ${local.last_checked_at.slice(11)}` : "",
          local.blocked_since ? `Blocked since: ${local.blocked_since.slice(11)}` : "",
        ].filter(Boolean),
        recheckHtml: local.state === "cooldown"
          ? (checkBusy ? "Checking now…" : `Recheck in: ${cdSpan(Math.min(nextFullS, Math.max(0, (local.cooldown_remaining_s || 0) - 60)), "", "", "Checking now…")}`)
          : "",
        err: local.last_error,
      },
    ];

    const proxyCards = proxies.map((p, idx) => {
      let recheckHtml = "";
      if (p.state === "offline" || p.state === "cooldown") {
        const soonest = Math.min(nextFullS, p.cooldown_remaining_s || nextFullS);
        recheckHtml = checkBusy ? "Checking now…" : `Recheck in: ${cdSpan(soonest, "", "", "Checking now…")}`;
      }
      return {
        target: p.id,
        btnLabel: "Test Proxy",
        label: p.label,
        name: p.name || "",
        proxyIdx: idx,
        enabled: true,
        state: p.state || "untested",
        rank: (local.egress_mode === "proxy" && local.fastest_proxy_id === p.id) ? (local.priority_rank || null) : null,
        cd: p.cooldown_remaining_s || 0,
        meta: [
          p.latency_ms ? `Amazon: ${p.latency_ms}ms` : (p.last_checked_at ? "Amazon: failed" : "Not tested yet"),
          `OK: ${p.ok || 0} / Fail: ${p.fail || 0}`,
          p.last_checked_at ? `Checked: ${p.last_checked_at.slice(11)}` : "",
          p.offline_since ? `Down since: ${p.offline_since.slice(11)}` : "",
        ].filter(Boolean),
        recheckHtml,
        err: p.last_error,
      };
    });
    if (adminSettings && adminSettings.proxies) {
      adminSettings.proxies.filter((p) => p.enabled === false).forEach((p) => {
        proxyCards.push({
          target: p.id,
          btnLabel: "Test Proxy",
          label: p.name ? `${p.name} (${p.masked})` : p.masked,
          name: p.name || "",
          proxyIdx: p.index,
          enabled: false,
          state: "paused",
          rank: null,
          cd: 0,
          meta: ["Paused (OFF) — skipped by router & checks"],
          recheckHtml: "",
          err: null,
        });
      });
    }

    const workerCards = nodes.map((n) => {
      let recheckHtml = "";
      if (n.state === "offline") {
        recheckHtml = checkBusy
          ? "Checking now…"
          : `Online ping in: ${cdSpan(nextPingS, "", "", "now")} · Full check in: ${cdSpan(nextFullS, "", "", "Checking now…")}`;
      } else if (n.state === "cooldown") {
        const soonest = Math.min(nextFullS, Math.max(0, (n.cooldown_remaining_s || 0) - 60));
        recheckHtml = checkBusy ? "Checking now…" : `Recheck in: ${cdSpan(soonest, "", "", "Checking now…")}`;
      }
      return {
        target: n.url,
        btnLabel: "Test Node",
        label: n.name ? `${n.name} (${n.url.replace(/^https?:\/\//, "")})` : n.url.replace(/^https?:\/\//, ""),
        name: n.name || "",
        enabled: true,
        state: n.state || "offline",
        rank: n.priority_rank || null,
        cd: n.cooldown_remaining_s || 0,
        meta: [
          n.amazon_latency_ms ? `Amazon: ${n.amazon_latency_ms}ms` : "Amazon: not tested",
          n.latency_ms ? `Ping: ${n.latency_ms}ms` : "Offline",
          `OK: ${n.ok || 0} / Fail: ${n.fail || 0}`,
          n.last_checked_at ? `Checked: ${n.last_checked_at.slice(11)}` : "",
          n.offline_since ? `Offline since: ${n.offline_since.slice(11)}` : "",
          n.blocked_since ? `Blocked since: ${n.blocked_since.slice(11)}` : "",
        ].filter(Boolean),
        recheckHtml,
        err: n.last_error,
      };
    });
    if (adminSettings && adminSettings.nodes_items) {
      adminSettings.nodes_items.filter((n) => n.enabled === false).forEach((n) => {
        workerCards.push({
          target: n.url,
          btnLabel: "Test Node",
          label: n.name ? `${n.name} (${n.url.replace(/^https?:\/\//, "")})` : n.url.replace(/^https?:\/\//, ""),
          name: n.name || "",
          enabled: false,
          state: "paused",
          rank: null,
          cd: 0,
          meta: ["Paused (OFF) — skipped by router & checks"],
          recheckHtml: "",
          err: null,
        });
      });
    }

    const renderCards = (list, prefix) => list.map((c, idx) => `
      <div class="node-box" style="${c.enabled === false ? "opacity:0.55;" : ""}">
        <div class="node-top">
          <span class="node-name">${c.rank ? `<span class="pill paged" style="margin-right:6px;">#${c.rank}${c.rank === 1 ? " Fastest" : ""}</span>` : ""}${escHtml(c.label)}</span>
          <span id="badge-${prefix}-${idx}">${c.state === "paused" ? '<span class="pill">PAUSED</span>' : stateBadge(c.state, c.cd)}</span>
        </div>
        <div class="node-meta">${c.meta.map((m) => `<span>${escHtml(m)}</span>`).join("")}${c.recheckHtml ? `<span style="color:#fbbf24;">${c.recheckHtml}</span>` : ""}</div>
        <div id="err-${prefix}-${idx}" class="node-err" style="${c.err ? "" : "display:none;"}">${c.err ? escHtml(c.err) : ""}</div>
        <div class="node-actions" style="flex-wrap:wrap;">
          ${c.enabled !== false ? `<button type="button" class="test-node-btn" data-prefix="${prefix}" data-idx="${idx}">${escHtml(c.btnLabel)}</button>` : ""}
          ${isAdmin && prefix !== "direct" ? `
            <button type="button" class="sv-toggle-btn" data-prefix="${prefix}" data-idx="${idx}">${c.enabled !== false ? "OFF" : "ON"}</button>
            <button type="button" class="sv-edit-btn" data-prefix="${prefix}" data-idx="${idx}">Edit</button>
          ` : ""}
          <span id="out-${prefix}-${idx}" class="node-test-out"></span>
        </div>
      </div>
    `).join("");

    main.innerHTML = `
      <div id="sv-edit-modal" class="modal-backdrop">
        <div class="modal-box">
          <h3 id="svm-title">Edit Item</h3>
          <p id="svm-sub"></p>
          <form id="svm-form">
            <div class="field-row">
              <label>Name (Label)</label>
              <input id="svm-name" type="text" placeholder="e.g. Suyel PC / Webshare Acc 1" maxlength="60" />
            </div>
            <div class="field-row">
              <label id="svm-url-label">URL</label>
              <input id="svm-url" type="text" style="font-family:var(--mono);" />
            </div>
            <div class="btn-row" style="justify-content:flex-end; margin-top:14px;">
              <button type="button" id="svm-cancel">Cancel</button>
              <button type="submit" class="primary">Save Changes</button>
            </div>
          </form>
        </div>
      </div>

      <div class="header-row" style="margin-bottom: 18px;">
        <div>
          <h2 class="ep-title">Servers, Proxies &amp; Cooldown Status</h2>
          <p class="ep-summary">All states persisted in SQLite DB · Last full check: ${w.last_amazon_check_at ? escHtml(w.last_amazon_check_at) : "not yet"} · Next full check in: <strong style="color:#fbbf24;">${fullCheckLabel}</strong> (Offline ping: every ${w.health_interval_s || 30}s · Cooldown: cPanel ${Math.round((w.local_cooldown_seconds || 1800) / 60)}m / Proxy ${Math.round((w.proxy_cooldown_seconds || 1800) / 60)}m / Workers ${Math.round((w.worker_cooldown_seconds || 900) / 60)}m)</p>
        </div>
        <div class="btn-row">
          <button type="button" id="sv-check-btn" class="primary">Run Full Amazon Check</button>
          <button type="button" id="sv-refresh-btn">Refresh Status</button>
        </div>
      </div>

      <section class="cluster-card">
        <div class="card-head"><h2>cPanel Main Server (Direct IP)</h2></div>
        <div class="node-grid">${renderCards(directCards, "direct")}</div>
      </section>

      <section class="cluster-card">
        <div class="card-head">
          <h2 id="proxies-head">Configured Proxies (${proxyCards.filter((p) => p.state === "healthy").length}/${proxyCards.length} Healthy)</h2>
          <span style="font-size: 12px; color: var(--muted)">Offline &amp; blocked proxies are automatically skipped</span>
        </div>
        <div class="node-grid">
          ${proxyCards.length ? renderCards(proxyCards, "proxy") : '<p style="color: var(--muted); margin: 0;">No AMAZON_PROXY configured on this server.</p>'}
        </div>
      </section>

      <section class="cluster-card">
        <div class="card-head">
          <h2>Worker Nodes (${w.online_count || 0}/${w.total_count || 0} Online)</h2>
          <span style="font-size: 12px; color: var(--muted)">Ranked by fastest Amazon speed</span>
        </div>
        <div class="node-grid">
          ${workerCards.length ? renderCards(workerCards, "worker") : '<p style="color: var(--muted); margin: 0;">No WORKER_NODES configured on this server.</p>'}
        </div>
      </section>
    `;

    document.getElementById("sv-refresh-btn").onclick = () => openServersView(false);
    document.getElementById("sv-check-btn").onclick = async (e) => {
      const b = e.target;
      b.disabled = true;
      b.textContent = "Checking all servers…";
      try { await fetch("/health/check-all"); } finally { await openServersView(false); }
    };
    main.querySelectorAll(".test-node-btn").forEach((btn) => {
      const prefix = btn.getAttribute("data-prefix");
      const idx = Number(btn.getAttribute("data-idx"));
      const card = prefix === "direct" ? directCards[idx] : (prefix === "proxy" ? proxyCards[idx] : workerCards[idx]);
      btn.dataset.origLabel = card.btnLabel;
      const outEl = document.getElementById(`out-${prefix}-${idx}`);
      const badgeEl = document.getElementById(`badge-${prefix}-${idx}`);
      const errEl = document.getElementById(`err-${prefix}-${idx}`);
      btn.onclick = () => testNodeTarget(card.target, btn, outEl, badgeEl, errEl);
    });
    if (isAdmin) {
      const svm = document.getElementById("sv-edit-modal");
      const svmTitle = document.getElementById("svm-title");
      const svmSub = document.getElementById("svm-sub");
      const svmName = document.getElementById("svm-name");
      const svmUrl = document.getElementById("svm-url");
      const svmUrlLabel = document.getElementById("svm-url-label");
      let svmHandler = null;
      document.getElementById("svm-cancel").onclick = () => { svm.style.display = "none"; };
      svm.onclick = (e) => { if (e.target === svm) svm.style.display = "none"; };
      document.getElementById("svm-form").onsubmit = async (e) => {
        e.preventDefault();
        if (svmHandler) await svmHandler(svmName.value.trim(), svmUrl.value.trim());
      };
      main.querySelectorAll(".sv-toggle-btn").forEach((btn) => {
        btn.onclick = async () => {
          const prefix = btn.getAttribute("data-prefix");
          const idx = Number(btn.getAttribute("data-idx"));
          const card = prefix === "proxy" ? proxyCards[idx] : workerCards[idx];
          btn.disabled = true;
          if (prefix === "proxy") {
            await fetch("/admin/proxies/toggle", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ index: card.proxyIdx, enabled: card.enabled }),
            });
          } else {
            await fetch("/admin/nodes/toggle", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ url: card.target }),
            });
          }
          openServersView(true);
        };
      });
      main.querySelectorAll(".sv-edit-btn").forEach((btn) => {
        btn.onclick = () => {
          const prefix = btn.getAttribute("data-prefix");
          const idx = Number(btn.getAttribute("data-idx"));
          const card = prefix === "proxy" ? proxyCards[idx] : workerCards[idx];
          if (prefix === "proxy") {
            svmTitle.textContent = `Edit ${card.label}`;
            svmSub.textContent = "Update Name and/or Proxy URL (leave URL blank to keep current URL).";
            svmName.value = card.name || "";
            svmUrl.value = "";
            svmUrlLabel.textContent = "New Proxy URL (optional)";
            svmUrl.placeholder = "http://user:pass@p.webshare.io:80";
            svmUrl.required = false;
            svmHandler = async (newName, newUrl) => {
              const r = await fetch("/admin/proxies/edit", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ index: card.proxyIdx, enabled: card.enabled, new_url: newUrl, name: newName }),
              });
              const d = await r.json();
              if (d.ok) { svm.style.display = "none"; openServersView(true); }
            };
          } else {
            svmTitle.textContent = "Edit Worker Node";
            svmSub.textContent = "Update display Name and/or Worker Node URL.";
            svmName.value = card.name || "";
            svmUrl.value = card.target;
            svmUrlLabel.textContent = "Worker Node URL";
            svmUrl.placeholder = "https://node5.goldenmarkstore.com";
            svmUrl.required = true;
            svmHandler = async (newName, newUrl) => {
              const r = await fetch("/admin/nodes/edit", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ old_url: card.target, new_url: newUrl, name: newName }),
              });
              const d = await r.json();
              if (d.ok) { svm.style.display = "none"; openServersView(true); }
            };
          }
          svm.style.display = "flex";
          svmName.focus();
        };
      });
    }
    stopAutoRefresh();
    if (checkBusy) {
      setTimeout(() => { if (ACTIVE_VIEW === "servers") openServersView(true); }, 6000);
    }
  } catch (err) {
    main.innerHTML = `<div class="cluster-card"><div class="card-head"><h2>Servers &amp; Cooldowns</h2><span class="status-pill status-err">Failed to load /health</span></div></div>`;
  }
}

function showSettingsToast(msg, ok = true) {
  const el = document.getElementById("settings-toast");
  if (!el) return;
  el.textContent = msg;
  el.className = "toast-msg " + (ok ? "toast-ok" : "toast-err");
  el.style.display = "block";
}

function updateAuthBadge(auth) {
  const b = document.getElementById("menu-auth-badge");
  if (!b || !auth) return;
  if (auth.authenticated) {
    b.textContent = "Admin";
    b.style.color = "var(--green)";
  } else if (auth.needs_setup) {
    b.textContent = "Setup";
    b.style.color = "#fbbf24";
  } else {
    b.textContent = "Login";
    b.style.color = "var(--muted)";
  }
}

async function openSettingsView(flashMsg = null) {
  ACTIVE_VIEW = "settings";
  ACTIVE = null;
  stopAutoRefresh();
  updateMenuHighlight();
  window.location.hash = "#settings";
  if (SPEC) renderNav(document.getElementById("filter").value);
  const main = document.getElementById("main");
  main.innerHTML = `<p style="color: var(--muted)">Checking authentication…</p>`;

  try {
    const aResp = await fetch("/admin/auth/status");
    const auth = await aResp.json();
    updateAuthBadge(auth);

    if (auth.needs_setup) {
      main.innerHTML = `
        <div class="auth-card">
          <h2>First-Time Admin Setup</h2>
          <p>Create an admin username &amp; password to unlock live Worker Nodes, Proxy, and Environment management (saved securely in SQLite).</p>
          <div id="settings-toast" class="toast-msg"></div>
          <form id="setup-form">
            <div class="field-row"><label>Username</label><input id="su-user" type="text" value="admin" required /></div>
            <div class="field-row"><label>Password (min 6 chars)</label><input id="su-pass" type="password" placeholder="Enter strong password" required minlength="6" /></div>
            <div class="field-row"><label>Confirm Password</label><input id="su-pass2" type="password" placeholder="Repeat password" required minlength="6" /></div>
            <button type="submit" class="primary" style="width:100%; margin-top:6px;">Create Admin Account &amp; Login</button>
          </form>
        </div>`;
      document.getElementById("setup-form").onsubmit = async (e) => {
        e.preventDefault();
        const u = document.getElementById("su-user").value.trim();
        const p1 = document.getElementById("su-pass").value;
        const p2 = document.getElementById("su-pass2").value;
        if (p1 !== p2) return showSettingsToast("Passwords do not match.", false);
        const r = await fetch("/admin/auth/setup", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username: u, password: p1 }),
        });
        const d = await r.json();
        if (!d.ok) return showSettingsToast(d.error || "Setup failed", false);
        openSettingsView("Admin account created & logged in!");
      };
      return;
    }

    if (!auth.authenticated) {
      main.innerHTML = `
        <div class="auth-card">
          <h2>Admin Login</h2>
          <p>Sign in to add/remove Worker Nodes, Proxies, and update live runtime settings without touching cPanel.</p>
          <div id="settings-toast" class="toast-msg"></div>
          <form id="login-form">
            <div class="field-row"><label>Username</label><input id="li-user" type="text" value="admin" required /></div>
            <div class="field-row"><label>Password</label><input id="li-pass" type="password" placeholder="Admin password" required /></div>
            <button type="submit" class="primary" style="width:100%; margin-top:6px;">Sign In</button>
          </form>
        </div>`;
      document.getElementById("login-form").onsubmit = async (e) => {
        e.preventDefault();
        const r = await fetch("/admin/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: document.getElementById("li-user").value.trim(),
            password: document.getElementById("li-pass").value,
          }),
        });
        const d = await r.json();
        if (!d.ok) return showSettingsToast(d.error || "Login failed", false);
        openSettingsView("Logged in successfully!");
      };
      return;
    }

    const [sResp, hResp] = await Promise.all([fetch("/admin/settings"), fetch("/health")]);
    const sData = await sResp.json();
    const hData = await hResp.json().catch(() => ({}));
    if (!sData.ok) return openSettingsView();
    const s = sData.settings;
    const hw = (hData && hData.workers) || {};
    updateSidebarBadges(hw);
    const nodeHealthMap = new Map((hw.nodes || []).map((n) => [n.url, n]));
    const proxyHealthMap = new Map((hw.proxies || []).map((p) => [p.id, p]));
    const healthChip = (enabled, info) => {
      if (!enabled) return `<span class="pill">PAUSED</span>`;
      if (!info) return `<span class="pill">UNTESTED</span>`;
      if (info.state === "healthy") {
        const ms = info.amazon_latency_ms || info.latency_ms;
        return `<span class="status-pill status-ok">HEALTHY${ms ? ` · ${ms}ms` : ""}</span>`;
      }
      if (info.state === "cooldown") {
        return `<span class="status-pill status-warn">${cdSpan(info.cooldown_remaining_s || 0, "CD (", ")", "RECHECKING")}</span>`;
      }
      if (info.state === "untested") return `<span class="pill">UNTESTED</span>`;
      return `<span class="status-pill status-err">OFFLINE</span>`;
    };

    main.innerHTML = `
      <div class="header-row" style="margin-bottom: 16px;">
        <div>
          <h2 class="ep-title">Admin Settings &amp; Live Env Manager</h2>
          <p class="ep-summary">Signed in as <strong>${escHtml(auth.username || "admin")}</strong> · Changes apply live across all cPanel processes instantly (no restart needed).</p>
        </div>
        <div class="btn-row">
          <button type="button" id="st-export-btn" class="primary">Export / Copy All</button>
          <button type="button" id="st-import-toggle-btn">Import JSON</button>
          <button type="button" id="st-reset-btn">Reset to Env Defaults</button>
          <button type="button" id="st-logout-btn" class="btn-danger">Logout</button>
        </div>
      </div>

      <div id="edit-modal" class="modal-backdrop">
        <div class="modal-box">
          <h3 id="em-title">Edit Item</h3>
          <p id="em-sub"></p>
          <form id="em-form">
            <div class="field-row">
              <label>Name (Label)</label>
              <input id="em-name" type="text" placeholder="e.g. Suyel PC / Webshare Acc 1" maxlength="60" />
            </div>
            <div class="field-row">
              <label id="em-url-label">URL</label>
              <input id="em-url" type="text" style="font-family:var(--mono);" />
            </div>
            <div class="btn-row" style="justify-content:flex-end; margin-top:14px;">
              <button type="button" id="em-cancel">Cancel</button>
              <button type="submit" class="primary">Save Changes</button>
            </div>
          </form>
        </div>
      </div>

      <div id="settings-toast" class="toast-msg"></div>

      <section id="backup-card" class="cluster-card" style="display:none;">
        <div class="card-head">
          <h2>Export / Import All Settings (JSON Backup)</h2>
          <button type="button" id="bk-close-btn">Close</button>
        </div>
        <p style="margin:0 0 10px; font-size:12.5px; color:var(--muted);">Copy this JSON to back up all Worker Nodes, Proxies, Names, ON/OFF states, and Env settings — or paste a backup JSON below and click <strong>Apply Import Live</strong>.</p>
        <textarea id="bk-textarea" rows="10" style="width:100%; background:var(--bg); border:1px solid var(--border); color:var(--text); font-family:var(--mono); font-size:12px; padding:10px; border-radius:6px; outline:none;" placeholder="Paste exported JSON backup here…"></textarea>
        <div class="btn-row" style="margin-top:10px;">
          <button type="button" id="bk-copy-btn">Copy JSON</button>
          <button type="button" id="bk-download-btn">Download .json</button>
          <button type="button" id="bk-apply-btn" class="primary">Apply Import Live</button>
        </div>
      </section>

      <div class="admin-two-col" style="margin-bottom: 16px;">
      <section class="cluster-card">
        <div class="card-head">
          <h2>Worker Nodes (${s.worker_nodes.length} Active / ${(s.nodes_items || []).length} Total)</h2>
          <span style="font-size:11.5px; color:var(--muted)">ON/OFF · Edit · Remove</span>
        </div>
        <div id="nodes-list">
          ${(s.nodes_items || []).length ? (s.nodes_items || []).map((n) => `
            <div class="list-item" style="${n.enabled ? "" : "opacity:0.55;"}">
              <div style="display:flex; align-items:center; gap:7px; min-width:0; flex:1;">
                ${healthChip(n.enabled, nodeHealthMap.get(n.url))}
                ${n.name ? `<span class="pill paged">${escHtml(n.name)}</span>` : ""}
                <span style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escHtml(n.url)}">${escHtml(n.url)}</span>
              </div>
              <div class="btn-row" style="flex-shrink:0;">
                <button type="button" class="toggle-node-btn" data-url="${escHtml(n.url)}">${n.enabled ? "OFF" : "ON"}</button>
                <button type="button" class="edit-node-btn" data-url="${escHtml(n.url)}" data-name="${escHtml(n.name || "")}">Edit</button>
                <button type="button" class="btn-danger rm-node-btn" data-url="${escHtml(n.url)}">Remove</button>
              </div>
            </div>
          `).join("") : '<p style="color:var(--muted); margin:0 0 8px;">No worker nodes configured yet.</p>'}
        </div>
        <div class="add-row">
          <input id="new-node-name" type="text" placeholder="Name (e.g. Suyel PC)" style="max-width:160px;" />
          <input id="new-node-url" type="url" placeholder="https://node5.goldenmarkstore.com" />
          <button type="button" id="add-node-btn" class="primary">Add Node</button>
        </div>
      </section>

      <section class="cluster-card">
        <div class="card-head">
          <h2>Configured Proxies (${s.proxies.filter((p) => p.enabled !== false).length} Active / ${s.proxies.length} Total)</h2>
          <span style="font-size:11.5px; color:var(--muted)">Passwords stay masked</span>
        </div>
        <div id="proxies-list">
          ${s.proxies.length ? s.proxies.map((p, i) => `
            <div class="list-item" style="${p.enabled !== false ? "" : "opacity:0.55;"}">
              <div style="display:flex; align-items:center; gap:7px; min-width:0; flex:1;">
                ${healthChip(p.enabled !== false, proxyHealthMap.get(p.id))}
                ${p.name ? `<span class="pill paged">${escHtml(p.name)}</span>` : ""}
                <span style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escHtml(p.masked)}">#${i + 1} · ${escHtml(p.masked)}</span>
              </div>
              <div class="btn-row" style="flex-shrink:0;">
                <button type="button" class="toggle-proxy-btn" data-idx="${p.index}" data-enabled="${p.enabled !== false ? "1" : "0"}">${p.enabled !== false ? "OFF" : "ON"}</button>
                <button type="button" class="edit-proxy-btn" data-idx="${p.index}" data-enabled="${p.enabled !== false ? "1" : "0"}" data-masked="${escHtml(p.masked)}" data-name="${escHtml(p.name || "")}">Edit</button>
                <button type="button" class="btn-danger rm-proxy-btn" data-idx="${p.index}" data-enabled="${p.enabled !== false ? "1" : "0"}">Remove</button>
              </div>
            </div>
          `).join("") : '<p style="color:var(--muted); margin:0 0 8px;">No proxies configured yet.</p>'}
        </div>
        <div class="add-row">
          <input id="new-proxy-name" type="text" placeholder="Name (e.g. Webshare #1)" style="max-width:160px;" />
          <input id="new-proxy-url" type="text" placeholder="http://user:pass@p.webshare.io:80" />
          <button type="button" id="add-proxy-btn" class="primary">Add Proxy</button>
        </div>
      </section>
      </div>

      <div class="admin-two-col">
      <section class="cluster-card">
        <div class="card-head">
          <h2>Cooldown, Health Check &amp; Routing Settings</h2>
          <span style="font-size:12px; color:var(--muted)">${s.has_db_overrides ? "Active DB overrides" : "Using cPanel ENV defaults"}</span>
        </div>
        <form id="env-form">
          <div class="settings-grid">
            <div class="field-row"><label>LOCAL_COOLDOWN_SECONDS (cPanel)</label><input id="st-local-cd" type="number" min="30" max="86400" value="${s.local_cooldown_seconds}" /></div>
            <div class="field-row"><label>WORKER_COOLDOWN_SECONDS</label><input id="st-worker-cd" type="number" min="30" max="86400" value="${s.worker_cooldown_seconds}" /></div>
            <div class="field-row"><label>PROXY_COOLDOWN_SECONDS</label><input id="st-proxy-cd" type="number" min="30" max="86400" value="${s.proxy_cooldown_seconds}" /></div>
            <div class="field-row"><label>AMAZON_CHECK_INTERVAL (seconds)</label><input id="st-check-int" type="number" min="60" max="86400" value="${s.amazon_check_interval}" /></div>
            <div class="field-row"><label>WORKER_HEALTH_TIMEOUT (seconds)</label><input id="st-health-to" type="number" min="2" max="30" value="${s.worker_health_timeout}" /></div>
            <div class="field-row"><label>AMAZON_CHECK_ASIN</label><input id="st-check-asin" type="text" maxlength="10" value="${escHtml(s.amazon_check_asin)}" /></div>
            <div class="field-row">
              <label>WORKER_FALLBACK_LOCAL</label>
              <select id="st-fallback">
                <option value="true" ${s.worker_fallback_local ? "selected" : ""}>true (Use cPanel if workers fail)</option>
                <option value="false" ${!s.worker_fallback_local ? "selected" : ""}>false (Workers only)</option>
              </select>
            </div>
          </div>
          <div class="btn-row" style="margin-top:12px;">
            <button type="submit" class="primary">Save &amp; Apply Live</button>
          </div>
        </form>
      </section>

      <section class="cluster-card">
        <div class="card-head"><h2>Change Admin Credentials</h2></div>
        <form id="pwd-form">
          <div class="field-row"><label>Current Password</label><input id="pw-cur" type="password" required /></div>
          <div class="field-row"><label>New Username</label><input id="pw-user" type="text" value="${escHtml(auth.username || "admin")}" required /></div>
          <div class="field-row"><label>New Password (min 6 chars)</label><input id="pw-new" type="password" minlength="6" required /></div>
          <button type="submit" style="margin-top:8px;">Update Credentials</button>
        </form>
      </section>
      </div>
    `;

    if (flashMsg) showSettingsToast(flashMsg, true);

    document.getElementById("st-logout-btn").onclick = async () => {
      await fetch("/admin/auth/logout", { method: "POST" });
      openSettingsView();
    };
    const bkCard = document.getElementById("backup-card");
    const bkArea = document.getElementById("bk-textarea");
    document.getElementById("bk-close-btn").onclick = () => { bkCard.style.display = "none"; };
    document.getElementById("st-export-btn").onclick = async () => {
      const r = await fetch("/admin/settings/export");
      const d = await r.json();
      if (!d.ok) return showSettingsToast(d.error || "Export failed", false);
      const txt = JSON.stringify(d.backup, null, 2);
      bkArea.value = txt;
      bkCard.style.display = "block";
      try {
        await navigator.clipboard.writeText(txt);
        showSettingsToast("All settings exported & copied to clipboard!", true);
      } catch (_) {
        showSettingsToast("Export ready below — click Copy JSON.", true);
      }
    };
    document.getElementById("st-import-toggle-btn").onclick = () => {
      bkCard.style.display = "block";
      bkArea.value = "";
      bkArea.focus();
    };
    document.getElementById("bk-copy-btn").onclick = async () => {
      if (!bkArea.value.trim()) return;
      try {
        await navigator.clipboard.writeText(bkArea.value);
        showSettingsToast("Copied JSON to clipboard!", true);
      } catch (_) {
        bkArea.select();
        document.execCommand("copy");
        showSettingsToast("Copied JSON!", true);
      }
    };
    document.getElementById("bk-download-btn").onclick = () => {
      if (!bkArea.value.trim()) return;
      const blob = new Blob([bkArea.value], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `amazon-scraper-backup-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
    };
    document.getElementById("bk-apply-btn").onclick = async () => {
      let parsed;
      try {
        parsed = JSON.parse(bkArea.value.trim());
      } catch (err) {
        return showSettingsToast("Invalid JSON format: " + err.message, false);
      }
      if (!confirm("Overwrite current Nodes, Proxies, Names & Env settings with this imported JSON?")) return;
      const r = await fetch("/admin/settings/import", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(parsed),
      });
      const d = await r.json();
      if (!d.ok) return showSettingsToast(d.error || "Import failed", false);
      openSettingsView("Backup imported & applied live across all processes!");
    };
    document.getElementById("st-reset-btn").onclick = async () => {
      if (!confirm("Reset all UI overrides and revert to cPanel environment variables?")) return;
      const r = await fetch("/admin/settings/reset", { method: "POST" });
      const d = await r.json();
      if (d.ok) openSettingsView("Reverted to cPanel environment defaults!");
    };
    document.getElementById("add-node-btn").onclick = async () => {
      const inp = document.getElementById("new-node-url");
      const nameInp = document.getElementById("new-node-name");
      const url = inp.value.trim();
      const name = (nameInp ? nameInp.value : "").trim();
      if (!url) return showSettingsToast("Please enter a worker node URL.", false);
      const r = await fetch("/admin/nodes/add", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url, name }),
      });
      const d = await r.json();
      if (!d.ok) return showSettingsToast(d.error || "Failed to add node", false);
      openSettingsView(`Added worker node: ${name || url}`);
    };
    main.querySelectorAll(".toggle-node-btn").forEach((b) => {
      b.onclick = async () => {
        const url = b.getAttribute("data-url");
        const r = await fetch("/admin/nodes/toggle", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
        });
        const d = await r.json();
        if (!d.ok) return showSettingsToast(d.error || "Toggle failed", false);
        openSettingsView(`Worker node ${url} turned ${d.enabled ? "ON" : "OFF"}!`);
      };
    });
    const emModal = document.getElementById("edit-modal");
    const emTitle = document.getElementById("em-title");
    const emSub = document.getElementById("em-sub");
    const emName = document.getElementById("em-name");
    const emUrl = document.getElementById("em-url");
    const emUrlLabel = document.getElementById("em-url-label");
    let emSubmitHandler = null;
    document.getElementById("em-cancel").onclick = () => { emModal.style.display = "none"; };
    emModal.onclick = (e) => { if (e.target === emModal) emModal.style.display = "none"; };
    document.getElementById("em-form").onsubmit = async (e) => {
      e.preventDefault();
      if (emSubmitHandler) await emSubmitHandler(emName.value.trim(), emUrl.value.trim());
    };
    const openEditModal = ({ title, sub, name, url, urlLabel, urlPlaceholder, urlRequired, onSave }) => {
      emTitle.textContent = title;
      emSub.textContent = sub;
      emName.value = name || "";
      emUrl.value = url || "";
      emUrlLabel.textContent = urlLabel || "URL";
      emUrl.placeholder = urlPlaceholder || "";
      emUrl.required = Boolean(urlRequired);
      emSubmitHandler = onSave;
      emModal.style.display = "flex";
      emName.focus();
    };

    main.querySelectorAll(".edit-node-btn").forEach((b) => {
      b.onclick = () => {
        const oldUrl = b.getAttribute("data-url");
        const oldName = b.getAttribute("data-name") || "";
        openEditModal({
          title: "Edit Worker Node",
          sub: "Update display name and/or worker node URL (applies live).",
          name: oldName,
          url: oldUrl,
          urlLabel: "Worker Node URL",
          urlPlaceholder: "https://node5.goldenmarkstore.com",
          urlRequired: true,
          onSave: async (newName, newUrl) => {
            const r = await fetch("/admin/nodes/edit", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ old_url: oldUrl, new_url: newUrl, name: newName }),
            });
            const d = await r.json();
            if (!d.ok) return showSettingsToast(d.error || "Edit failed", false);
            emModal.style.display = "none";
            openSettingsView(`Updated worker node: ${newName || newUrl}!`);
          },
        });
      };
    });
    main.querySelectorAll(".rm-node-btn").forEach((b) => {
      b.onclick = async () => {
        const url = b.getAttribute("data-url");
        if (!confirm(`Remove worker node ${url}?`)) return;
        const r = await fetch("/admin/nodes/remove", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
        });
        const d = await r.json();
        if (d.ok) openSettingsView(`Removed worker node: ${url}`);
      };
    });
    document.getElementById("add-proxy-btn").onclick = async () => {
      const inp = document.getElementById("new-proxy-url");
      const nameInp = document.getElementById("new-proxy-name");
      const url = inp.value.trim();
      const name = (nameInp ? nameInp.value : "").trim();
      if (!url) return showSettingsToast("Please enter a proxy URL.", false);
      const r = await fetch("/admin/proxies/add", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url, name }),
      });
      const d = await r.json();
      if (!d.ok) return showSettingsToast(d.error || "Failed to add proxy", false);
      openSettingsView(`Added proxy${name ? ": " + name : ""} & applied live!`);
    };
    main.querySelectorAll(".toggle-proxy-btn").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.getAttribute("data-idx"));
        const enabled = b.getAttribute("data-enabled") === "1";
        const r = await fetch("/admin/proxies/toggle", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ index: idx, enabled }),
        });
        const d = await r.json();
        if (!d.ok) return showSettingsToast(d.error || "Toggle failed", false);
        openSettingsView(`Proxy turned ${d.enabled ? "ON" : "OFF"}!`);
      };
    });
    main.querySelectorAll(".edit-proxy-btn").forEach((b) => {
      b.onclick = () => {
        const idx = Number(b.getAttribute("data-idx"));
        const enabled = b.getAttribute("data-enabled") === "1";
        const masked = b.getAttribute("data-masked") || "";
        const oldName = b.getAttribute("data-name") || "";
        openEditModal({
          title: `Edit Proxy #${idx + 1}`,
          sub: `Current: ${masked}. Leave URL blank to keep existing proxy URL & only update Name.`,
          name: oldName,
          url: "",
          urlLabel: "New Proxy URL (optional)",
          urlPlaceholder: "http://username:password@p.webshare.io:80",
          urlRequired: false,
          onSave: async (newName, newUrl) => {
            const r = await fetch("/admin/proxies/edit", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ index: idx, enabled, new_url: newUrl, name: newName }),
            });
            const d = await r.json();
            if (!d.ok) return showSettingsToast(d.error || "Edit failed", false);
            emModal.style.display = "none";
            openSettingsView(`Updated proxy${newName ? ": " + newName : ""}!`);
          },
        });
      };
    });
    main.querySelectorAll(".rm-proxy-btn").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.getAttribute("data-idx"));
        const enabled = b.getAttribute("data-enabled") === "1";
        if (!confirm(`Remove Proxy #${idx + 1}?`)) return;
        const r = await fetch("/admin/proxies/remove", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ index: idx, enabled }),
        });
        const d = await r.json();
        if (d.ok) openSettingsView("Removed proxy!");
      };
    });
    document.getElementById("env-form").onsubmit = async (e) => {
      e.preventDefault();
      const r = await fetch("/admin/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          local_cooldown_seconds: Number(document.getElementById("st-local-cd").value),
          worker_cooldown_seconds: Number(document.getElementById("st-worker-cd").value),
          proxy_cooldown_seconds: Number(document.getElementById("st-proxy-cd").value),
          amazon_check_interval: Number(document.getElementById("st-check-int").value),
          worker_health_timeout: Number(document.getElementById("st-health-to").value),
          amazon_check_asin: document.getElementById("st-check-asin").value.trim().toUpperCase(),
          worker_fallback_local: document.getElementById("st-fallback").value === "true",
        }),
      });
      const d = await r.json();
      if (!d.ok) return showSettingsToast(d.error || "Failed to save settings", false);
      showSettingsToast("Settings saved & applied live across all processes!", true);
    };
    document.getElementById("pwd-form").onsubmit = async (e) => {
      e.preventDefault();
      const r = await fetch("/admin/auth/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: document.getElementById("pw-cur").value,
          new_username: document.getElementById("pw-user").value.trim(),
          new_password: document.getElementById("pw-new").value,
        }),
      });
      const d = await r.json();
      if (!d.ok) return showSettingsToast(d.error || "Failed to update credentials", false);
      openSettingsView("Admin credentials updated!");
    };
  } catch (err) {
    main.innerHTML = `<div class="cluster-card"><div class="card-head"><h2>Admin Settings</h2><span class="status-pill status-err">Failed to load /admin/auth/status</span></div></div>`;
  }
}

let LAST_INSPECT_LOG = null;
let LOGS_STATE = { page: 1, per_page: 25, q: "", status: "", cache: "" };

function initLogInspectorModal() {
  const modal = document.getElementById("log-inspect-modal");
  if (!modal) return;
  document.getElementById("li-close").onclick = () => { modal.style.display = "none"; };
  modal.onclick = (e) => { if (e.target === modal) modal.style.display = "none"; };
  document.getElementById("li-copy-url").onclick = async () => {
    if (!LAST_INSPECT_LOG || !LAST_INSPECT_LOG.full_url) return;
    try { await navigator.clipboard.writeText(LAST_INSPECT_LOG.full_url); } catch (_) {}
  };
  document.getElementById("li-copy-body").onclick = async () => {
    if (!LAST_INSPECT_LOG) return;
    try { await navigator.clipboard.writeText(LAST_INSPECT_LOG.response_body || ""); } catch (_) {}
  };
}

async function openLogInspector(logId) {
  const modal = document.getElementById("log-inspect-modal");
  const titleEl = document.getElementById("li-title");
  const subEl = document.getElementById("li-sub");
  const bodyEl = document.getElementById("li-body");
  if (!modal) return;
  titleEl.textContent = `Request #${logId}`;
  subEl.textContent = "Loading…";
  bodyEl.innerHTML = `<p style="color:var(--muted);">Loading full request &amp; response details…</p>`;
  modal.style.display = "flex";
  try {
    const resp = await fetch(`/health/logs/${logId}`);
    const d = await resp.json();
    if (!resp.ok || d.error) {
      bodyEl.innerHTML = `<p style="color:var(--red);">${escHtml(d.error || "Failed to load log details")}</p>`;
      return;
    }
    LAST_INSPECT_LOG = d;
    titleEl.textContent = `${d.method || "GET"} ${d.path}`;
    subEl.textContent = `#${d.id} · ${d.time}`;

    let formattedBody = d.response_body || "";
    try {
      formattedBody = JSON.stringify(JSON.parse(formattedBody), null, 2);
    } catch (_) {}
    const sizeKb = ((d.response_size || 0) / 1024).toFixed(1);
    const reqHdrJson = JSON.stringify(d.request_headers || {}, null, 2);
    const resHdrJson = JSON.stringify(d.response_headers || {}, null, 2);
    const qParamsJson = JSON.stringify(d.query_params || {}, null, 2);

    bodyEl.innerHTML = `
      <div class="inspect-kv">
        <div class="inspect-kv-item"><div class="lbl">Status</div><div class="val"><span class="status-pill ${d.status < 400 ? "status-ok" : "status-err"}">${d.status}</span></div></div>
        <div class="inspect-kv-item"><div class="lbl">Cache</div><div class="val">${d.cache === "HIT" ? '<span class="status-pill status-ok">HIT</span>' : `<span class="pill paged">${escHtml(d.cache || "MISS")}</span>`}</div></div>
        <div class="inspect-kv-item"><div class="lbl">Served By</div><div class="val">${escHtml(d.served_by || "—")}</div></div>
        <div class="inspect-kv-item"><div class="lbl">Latency / Size</div><div class="val">${d.latency_ms} ms · ${sizeKb} KB</div></div>
        <div class="inspect-kv-item"><div class="lbl">Client IP</div><div class="val">${escHtml(d.client_ip || "—")}</div></div>
      </div>

      <div class="inspect-kv-item" style="margin-bottom:14px;">
        <div class="lbl">Full Request URL</div>
        <div class="val">${escHtml(d.full_url || d.path)}</div>
      </div>

      <div class="tab-bar" style="margin-bottom:12px;">
        <button type="button" class="tab-btn active" data-ltab="resp">Response Body (${sizeKb} KB)</button>
        <button type="button" class="tab-btn" data-ltab="params">Query / Payload (${Object.keys(d.query_params || {}).length})</button>
        <button type="button" class="tab-btn" data-ltab="reqh">Request Headers (${Object.keys(d.request_headers || {}).length})</button>
        <button type="button" class="tab-btn" data-ltab="resh">Response Headers (${Object.keys(d.response_headers || {}).length})</button>
      </div>

      <pre id="li-tab-resp" class="inspect-pre">${formattedBody ? highlightJson(formattedBody) : '<span style="color:var(--muted)">(empty body)</span>'}</pre>
      <pre id="li-tab-params" class="inspect-pre" style="display:none;">${highlightJson(qParamsJson)}</pre>
      <pre id="li-tab-reqh" class="inspect-pre" style="display:none;">${highlightJson(reqHdrJson)}</pre>
      <pre id="li-tab-resh" class="inspect-pre" style="display:none;">${highlightJson(resHdrJson)}</pre>
    `;

    bodyEl.querySelectorAll("[data-ltab]").forEach((tb) => {
      tb.onclick = () => {
        const key = tb.getAttribute("data-ltab");
        bodyEl.querySelectorAll("[data-ltab]").forEach((x) => x.classList.toggle("active", x === tb));
        ["resp", "params", "reqh", "resh"].forEach((k) => {
          const el = document.getElementById(`li-tab-${k}`);
          if (el) el.style.display = k === key ? "block" : "none";
        });
      };
    });
  } catch (err) {
    bodyEl.innerHTML = `<p style="color:var(--red);">Failed to load log details: ${escHtml(err)}</p>`;
  }
}

async function openLogsView(pageOverride = null) {
  ACTIVE_VIEW = "logs";
  ACTIVE = null;
  stopAutoRefresh();
  updateMenuHighlight();
  window.location.hash = "#logs";
  if (SPEC) renderNav(document.getElementById("filter").value);
  if (pageOverride !== null) LOGS_STATE.page = pageOverride;

  const main = document.getElementById("main");
  main.innerHTML = `<p style="color: var(--muted)">Loading request logs…</p>`;

  try {
    const qs = new URLSearchParams({
      page: String(LOGS_STATE.page),
      per_page: String(LOGS_STATE.per_page),
    });
    if (LOGS_STATE.q) qs.set("q", LOGS_STATE.q);
    if (LOGS_STATE.status) qs.set("status", LOGS_STATE.status);
    if (LOGS_STATE.cache) qs.set("cache", LOGS_STATE.cache);

    const [lResp, aResp] = await Promise.all([fetch(`/health/logs?${qs.toString()}`), fetch("/admin/auth/status")]);
    const data = await lResp.json();
    const auth = await aResp.json().catch(() => ({ authenticated: false }));
    const isAdmin = Boolean(auth && auth.authenticated);
    updateAuthBadge(auth);

    const badge = document.getElementById("menu-logs-badge");
    if (badge) badge.textContent = String(data.total || 0);

    const items = data.items || [];
    main.innerHTML = `
      <div class="header-row" style="margin-bottom: 16px;">
        <div>
          <h2 class="ep-title">API Request Logs (${data.total || 0} stored)</h2>
          <p class="ep-summary">Browse all API calls with pagination &amp; inspect full request headers, query payload, response headers &amp; JSON body.</p>
        </div>
        <div class="btn-row">
          <button type="button" id="lg-refresh-btn" class="primary">Refresh</button>
          ${isAdmin ? '<button type="button" id="lg-clear-btn" class="btn-danger">Clear Logs</button>' : ""}
        </div>
      </div>

      <div class="logs-toolbar">
        <input id="lg-search" type="text" placeholder="Search endpoint, ASIN, query, proxy, node, IP…" value="${escHtml(LOGS_STATE.q)}" />
        <select id="lg-status">
          <option value="" ${LOGS_STATE.status === "" ? "selected" : ""}>All Status</option>
          <option value="ok" ${LOGS_STATE.status === "ok" ? "selected" : ""}>2xx OK</option>
          <option value="err" ${LOGS_STATE.status === "err" ? "selected" : ""}>4xx / 5xx Errors</option>
        </select>
        <select id="lg-cache">
          <option value="" ${LOGS_STATE.cache === "" ? "selected" : ""}>All Cache</option>
          <option value="HIT" ${LOGS_STATE.cache === "HIT" ? "selected" : ""}>Cache HIT</option>
          <option value="MISS" ${LOGS_STATE.cache === "MISS" ? "selected" : ""}>Cache MISS</option>
        </select>
        <select id="lg-per-page">
          <option value="25" ${LOGS_STATE.per_page === 25 ? "selected" : ""}>25 / page</option>
          <option value="50" ${LOGS_STATE.per_page === 50 ? "selected" : ""}>50 / page</option>
          <option value="100" ${LOGS_STATE.per_page === 100 ? "selected" : ""}>100 / page</option>
        </select>
        <button type="button" id="lg-apply-btn">Filter</button>
      </div>

      <section class="cluster-card" style="padding:0; overflow:hidden;">
        <div style="overflow-x:auto;">
          ${items.length ? `
            <table class="req-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Time</th>
                  <th>Endpoint &amp; Query</th>
                  <th>Status</th>
                  <th>Cache</th>
                  <th>Served By</th>
                  <th>Latency</th>
                  <th>Size</th>
                  <th style="text-align:right;">Details</th>
                </tr>
              </thead>
              <tbody>
                ${items.map((r) => `
                  <tr>
                    <td style="color:var(--muted);">${r.id}</td>
                    <td style="white-space:nowrap;">${escHtml(r.time)}</td>
                    <td style="max-width:340px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escHtml(r.path + (r.query_string ? "?" + r.query_string : ""))}">
                      <strong>${escHtml(r.path)}</strong>${r.query_string ? `<span style="color:var(--muted);">?${escHtml(r.query_string)}</span>` : ""}
                    </td>
                    <td><span class="status-pill ${r.status < 400 ? "status-ok" : "status-err"}">${r.status}</span></td>
                    <td>${r.cache === "HIT" ? '<span class="status-pill status-ok">HIT</span>' : `<span class="pill paged">${escHtml(r.cache || "MISS")}</span>`}</td>
                    <td style="white-space:nowrap;">${escHtml(String(r.served_by || "").replace(/^https?:\/\//, ""))}</td>
                    <td style="white-space:nowrap;">${r.latency_ms} ms</td>
                    <td style="white-space:nowrap; color:var(--muted);">${((r.response_size || 0) / 1024).toFixed(1)} KB</td>
                    <td style="text-align:right;"><button type="button" class="inspect-log-btn" data-id="${r.id}" style="padding:4px 10px; font-size:11.5px;">Inspect</button></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          ` : '<p style="padding:18px; margin:0; color:var(--muted);">No matching API request logs found.</p>'}
        </div>
        <div class="pager">
          <span>Page <strong>${data.page}</strong> of <strong>${data.total_pages}</strong> · Total <strong>${data.total}</strong> requests</span>
          <div class="btn-row">
            <button type="button" id="lg-prev" ${data.page <= 1 ? "disabled" : ""}>← Prev</button>
            <button type="button" id="lg-next" ${data.page >= data.total_pages ? "disabled" : ""}>Next →</button>
          </div>
        </div>
      </section>
    `;

    const applyFilter = () => {
      LOGS_STATE.q = document.getElementById("lg-search").value.trim();
      LOGS_STATE.status = document.getElementById("lg-status").value;
      LOGS_STATE.cache = document.getElementById("lg-cache").value;
      LOGS_STATE.per_page = Number(document.getElementById("lg-per-page").value) || 25;
      openLogsView(1);
    };
    document.getElementById("lg-apply-btn").onclick = applyFilter;
    document.getElementById("lg-refresh-btn").onclick = () => openLogsView();
    document.getElementById("lg-search").onkeydown = (e) => { if (e.key === "Enter") applyFilter(); };
    document.getElementById("lg-status").onchange = applyFilter;
    document.getElementById("lg-cache").onchange = applyFilter;
    document.getElementById("lg-per-page").onchange = applyFilter;
    document.getElementById("lg-prev").onclick = () => openLogsView(Math.max(1, data.page - 1));
    document.getElementById("lg-next").onclick = () => openLogsView(Math.min(data.total_pages, data.page + 1));
    const clrBtn = document.getElementById("lg-clear-btn");
    if (clrBtn) {
      clrBtn.onclick = async () => {
        if (!confirm("Clear all stored request logs?")) return;
        await fetch("/admin/logs/clear", { method: "POST" });
        openLogsView(1);
      };
    }
    main.querySelectorAll(".inspect-log-btn").forEach((b) => {
      b.onclick = () => openLogInspector(Number(b.getAttribute("data-id")));
    });
  } catch (err) {
    main.innerHTML = `<div class="cluster-card"><div class="card-head"><h2>Request Logs</h2><span class="status-pill status-err">Failed to load /health/logs</span></div></div>`;
  }
}

async function init() {
  initLogInspectorModal();
  document.getElementById("menu-overview").onclick = () => openOverviewView(false);
  document.getElementById("menu-servers").onclick = () => openServersView(false);
  document.getElementById("menu-logs").onclick = () => openLogsView(1);
  document.getElementById("menu-settings").onclick = () => openSettingsView();
  fetch("/admin/auth/status").then((r) => r.json()).then(updateAuthBadge).catch(() => {});
  const resp = await fetch("/docs/spec.json");
  SPEC = await resp.json();
  document.getElementById("ep-count").textContent =
    `${SPEC.endpoints.length} endpoints · ${SPEC.countries.length} marketplaces`;
  document.getElementById("filter").addEventListener("input", (e) => renderNav(e.target.value));
  const hash = window.location.hash;
  if (hash === "#servers") {
    openServersView(false);
  } else if (hash === "#logs") {
    openLogsView(1);
  } else if (hash === "#settings") {
    openSettingsView();
  } else if (hash && hash.startsWith("#/")) {
    const ep = SPEC.endpoints.find((e) => e.path === hash.slice(1));
    if (ep) {
      selectEndpoint(ep);
      fetch("/health").then((r) => r.json()).then((h) => updateSidebarBadges(h.workers)).catch(() => {});
    } else {
      openOverviewView(false);
    }
  } else {
    openOverviewView(false);
  }
}

init();
</script>
</body>
</html>
"""
