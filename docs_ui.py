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
    "/products/details": {
        "group": "Products",
        "title": "Product Details",
        "summary": "Full product details: price, list price, stock, buybox, seller, images, specs, rating, variations & reviews.",
        "examples": {"product": "B07QSFHT27", "country": "US"},
    },
    "/products/bulk": {
        "group": "Products",
        "title": "Bulk Products",
        "summary": "Summary (price, stock, rating, image, brand) for up to 10 comma-separated ASINs or Amazon links.",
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
    "products": "Up to 10 comma-separated ASINs or product URLs",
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
  .status-pill { font-family: var(--mono); font-weight: 700; padding: 2px 8px; border-radius: 4px; }
  .status-ok { background: rgba(52, 211, 153, 0.16); color: var(--green); }
  .status-err { background: rgba(248, 113, 113, 0.16); color: var(--red); }

  .response-pre { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 14px; font-family: var(--mono); font-size: 12.5px; line-height: 1.5; max-height: 62vh; overflow: auto; margin: 0; white-space: pre; }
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

  <main class="main" id="main">
    <p style="color: var(--muted)">Loading API specification…</p>
  </main>
</div>

<script>
let SPEC = null;
let ACTIVE = null;
let LAST_JSON = "";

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

async function sendRequest() {
  const btn = document.getElementById("send-btn");
  const statusBar = document.getElementById("status-bar");
  const outEl = document.getElementById("response-out");
  const url = buildUrl();

  btn.disabled = true;
  btn.textContent = "Fetching from Amazon…";
  statusBar.innerHTML = `<span style="color: var(--muted)">Requesting…</span>`;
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
    statusBar.innerHTML = `
      <span class="status-pill ${okClass}">${resp.status} ${escHtml(resp.statusText || "")}</span>
      <span style="color: var(--muted)">${elapsed} ms</span>
      <span style="color: var(--muted)">${kb} KB</span>`;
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
            <span>Response JSON</span>
            <button type="button" id="copy-json-btn">Copy JSON</button>
          </div>
          <pre id="response-out" class="response-pre" style="color: var(--muted)">No response yet.</pre>
        </div>
      </section>
    </div>
  `;

  document.getElementById("fill-btn").onclick = fillExamples;
  document.getElementById("clear-btn").onclick = clearForm;
  document.getElementById("param-form").onsubmit = (e) => { e.preventDefault(); sendRequest(); };
  document.getElementById("copy-url-btn").onclick = (e) => copyText(buildUrl(), e.target);
  document.getElementById("copy-curl-btn").onclick = (e) => copyText(`curl "${buildUrl()}"`, e.target);
  document.getElementById("copy-json-btn").onclick = (e) => copyText(LAST_JSON || "", e.target);

  for (const p of ep.params) {
    const el = document.getElementById("p_" + p.name);
    if (el) el.addEventListener("input", updateSnippets);
    if (el) el.addEventListener("change", updateSnippets);
  }

  fillExamples();
}

async function init() {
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
