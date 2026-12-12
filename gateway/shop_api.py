"""The chat's Buy cards and the Buy button (12 Dec).

``GET /api/v2/shop/offers/<id>`` gives the card its contents from the web reader's own record (never from what the
model wrote): name, shop, price, delivery, whether it is still there. ``GET /shop/go/<id>`` is where the Buy button
goes: it checks the person may see the offer, asks the reader where to send them, notes that they opened it
(gateway/shop_offers.py, 30 days, this machine only) and redirects with no referrer, so the house's own address never
reaches a shop. The checkout address is passed on exactly as Shopify gave it and is never logged or stored.

Looking closer (12 Dec): ``/detail`` gives the card's sheet (pictures, description, choices), ``/choose`` the price and
stock of a picked colour or size, ``/img/<n>`` a picture, fetched by the reader from Shopify's CDN and passed on from
here, so a phone never talks to a shop or a CDN. ``/open`` takes the variant and whether to go to checkout or the
shop's page. No address of any kind is logged or stored here.

Both need a signed-in session and the agent's person (or an admin who may use that agent); neither is admin-only.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from aiohttp import web

from gateway import shopify_agent as sa
from gateway import shop_offers

logger = logging.getLogger("logos.shop")
OFFER = re.compile(r"^of_[0-9a-f]{24}$")
TIMEOUT = 12.0
MAX_PICTURES = 6
MAX_REPLY = 3_000_000                  # a picture is at most 2 MB
SIZES = (160, 480, 960)
PICTURE_TYPES = ("image/webp", "image/jpeg", "image/png")
BUSY = "The shop is busy. Try again in a few minutes."
UNREACHABLE = "The shop could not be reached. Try again in a few minutes."
NO_CHOICE = "That choice is not available."
POLICY_LABELS = {"refund_policy": "Returns policy", "shipping_policy": "Shipping policy", "terms_of_service": "Terms of sale"}
TO = re.compile(r"^(checkout|page|policy:(refund_policy|shipping_policy|terms_of_service))$")


def _reader(app: web.Application) -> Tuple[str, str]:
    """(the reader's /offer address, its token); asked of the host once and remembered."""
    got = app.get("shop_reader")
    if not got:
        from gateway import agent_chat
        from gateway.web_host import WebHost
        runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
        if runtime is None:
            raise OSError("no agents here")
        host = WebHost(runtime)
        got = app["shop_reader"] = (host.offers_url(), host.shop_token())
    return got


def _ask_raw(app: web.Application, method: str, path: str, body: Any = None) -> Tuple[int, str, bytes]:
    """Blocking: the reader's (status, content type, bytes). A JSON ``body`` goes with a POST. OSError when it cannot be
    reached."""
    base, token = _reader(app)
    headers = {"Authorization": f"Bearer {token}"}
    data = b"" if method == "POST" else None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(base + path, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read(MAX_REPLY)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read(MAX_REPLY)
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        app.pop("shop_reader", None)
        raise OSError(type(e).__name__)


def _ask(app: web.Application, method: str, path: str, body: Any = None) -> Tuple[int, Dict[str, Any]]:
    """Blocking: the reader's JSON answer. OSError when it cannot be reached."""
    status, _ctype, raw = _ask_raw(app, method, path, body)
    try:
        got = json.loads(raw or b"{}")
    except ValueError:
        got = {}
    return status, got if isinstance(got, dict) else {}


def _store(app: web.Application) -> shop_offers.Offers:
    store = app.get("shop_offers")
    if store is None:
        from gateway import agent_chat
        runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
        store = app["shop_offers"] = shop_offers.Offers(shop_offers.path_for(getattr(runtime, "env", None) or {}))
    return store


async def _may_see(request: web.Request, agent: str) -> Tuple[str, bool]:
    from gateway import dashboard_api
    user = dashboard_api._user(request)
    return user["username"], agent in await dashboard_api._visible_agents(request, user["username"])


def _day(iso: str) -> str:
    try:
        d = dt.date.fromisoformat(iso)
    except ValueError:
        return ""
    return f"{d:%a} {d.day} {d:%b}"


def _delivery_text(cost: Any, by: Any, cur: str) -> str:
    if cost is None:
        return "Delivery shown at checkout"
    if cost == 0:
        return "Free delivery" + (f" · by {_day(by or '')}" if _day(by or "") else "")
    return "Delivery " + sa.money(cost, cur) + (f" · by {_day(by or '')}" if _day(by or "") else "")


def _rating_text(r: Any) -> str:
    """"4.8 ★ (40)", always out of five."""
    try:
        value, top = float(r["value"]), float(r["scale_max"])
        count = int(r.get("count") or 0)
    except (TypeError, ValueError, KeyError):
        return ""
    if not 0 < top <= 10:
        return ""
    return f"{round(value * 5 / top, 1):g} ★" + (f" ({count})" if count else "")


WORDS = (("size", "size"), ("colour", "colour"), ("color", "colour"), ("material", "material"))


def _choices_text(choices: Any) -> str:
    """"2 colours", "3 sizes" or "2 choices": the first option with more than one value."""
    for c in choices or []:
        try:
            n = int(c["count"])
        except (TypeError, ValueError, KeyError):
            continue
        if n > 1:
            name = str(c.get("name") or "").lower()
            word = next((w for k, w in WORDS if k in name), "")
            return f"{n} {word}s" if word else f"{n} choices"
    return ""


def _checked(at: Any) -> str:
    return dt.datetime.fromtimestamp(float(at)).strftime("%H:%M") if at else ""


def card(offer: Dict[str, Any], held: str) -> Dict[str, Any]:
    cur = str(offer.get("currency") or "")
    variant = sa.variant_label(offer.get("title"), offer.get("variant_title"))
    available = offer.get("available") is not False
    image = offer.get("image")
    return {"name": offer.get("title") or "", "variant": variant, "shop": offer.get("shop_name") or "",
            "price": sa.money(offer.get("price_minor"), cur), "price_minor": offer.get("price_minor"), "currency": cur,
            "list_price": sa.money(offer["list_minor"], cur) if offer.get("list_minor") else "",
            "delivery": _delivery_text(offer.get("delivery_minor"), offer.get("delivery_by"), cur),
            "warning": offer.get("warning") or "", "available": available,
            "stale": bool(offer.get("stale")), "checked": _checked(offer.get("checked_at")),
            "link": offer.get("link") or "shop_page", "held": held, "buy": available and not held,
            "thumb": bool(offer.get("thumb")), "image": image if isinstance(image, int) else None,
            "rating": _rating_text(offer.get("rating")), "choices": _choices_text(offer.get("choices")),
            "running_low": bool(offer.get("running_low"))}


def _variant(v: Dict[str, Any], held: str) -> Dict[str, Any]:
    """The reader's variant view as the sheet shows it."""
    cur = str(v.get("currency") or "")
    available = v.get("available") is not False
    opts = [{"name": str(o.get("name") or ""), "label": str(o.get("label") or "")} for o in v.get("options") or [] if isinstance(o, dict)]
    return {"key": str(v.get("key") or ""), "label": ", ".join(o["label"] for o in opts), "options": opts,
            "price": sa.money(v.get("price_minor"), cur),
            "list_price": sa.money(v["list_minor"], cur) if v.get("list_minor") else "",
            "available": available, "running_low": bool(v.get("running_low")),
            "delivery": _delivery_text(v.get("delivery_minor"), v.get("delivery_by"), cur),
            "image": v["image"] if isinstance(v.get("image"), int) else None, "buy": available and not held,
            "link": v.get("link") or "shop_page", "stale": bool(v.get("stale")), "checked": _checked(v.get("checked_at"))}


def _json_gone() -> web.HTTPNotFound:
    return web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")


async def _seen(request: web.Request, oid: str) -> Tuple[str, Dict[str, Any], str]:
    """(username, the kept row, what holds Buy back) for an offer this person may see; 404 otherwise (also when it is
    not known here and the reader no longer has it), 503 when the reader cannot be reached."""
    if not OFFER.match(oid):
        raise _json_gone()
    app = request.app
    store = await asyncio.to_thread(_store, app)
    row = await asyncio.to_thread(store.get, oid)
    if row is None:
        try:
            status, offer = await asyncio.to_thread(_ask, app, "GET", f"/{oid}")
        except OSError:
            raise web.HTTPServiceUnavailable(text='{"error":"unavailable"}', content_type="application/json")
        if status != 200:
            raise _json_gone()
        await asyncio.to_thread(store.put, oid, offer)
        row = await asyncio.to_thread(store.get, oid)
    username, ok = await _may_see(request, row["agent"])
    if not ok:
        raise _json_gone()
    return username, row, await asyncio.to_thread(store.may_buy, row, username)


async def offer_card(request: web.Request) -> web.Response:
    oid = request.match_info["id"]
    if not OFFER.match(oid):
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    app = request.app
    try:
        status, offer = await asyncio.to_thread(_ask, app, "GET", f"/{oid}")
    except OSError:
        return web.json_response({"error": "unavailable"}, status=503)
    store = await asyncio.to_thread(_store, app)
    if status == 404:
        row = await asyncio.to_thread(store.get, oid)
        if row is None or not (await _may_see(request, row["agent"]))[1]:
            raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
        return web.json_response({"expired": True})
    if status != 200:
        return web.json_response({"error": "unavailable"}, status=503)
    username, ok = await _may_see(request, str(offer.get("agent") or ""))
    if not ok:
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    await asyncio.to_thread(store.put, oid, offer)
    row = await asyncio.to_thread(store.get, oid) or {}
    held = await asyncio.to_thread(store.may_buy, row, username)
    return web.json_response(card(offer, held))


PAGE = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>Logos</title><body style='font:16px system-ui;max-width:30em;margin:3em auto;padding:0 1em'><p>{text}</p>")


def _page(text: str, status: int) -> web.Response:
    return web.Response(text=PAGE.format(text=text), status=status, content_type="text/html",
                        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


async def _open(request: web.Request, oid: str, variant: str = "", to: str = "checkout") -> Tuple[Optional[str], str, int]:
    """(the shop's address, "", 200), or (None, what to tell the person, status). Shared by the redirect and the
    app's own Buy button. ``variant``: a number from the sheet ("" = the card's own); ``to``: "checkout" or "page"."""
    app = request.app
    if not OFFER.match(oid):
        return None, "This offer has expired. Ask again.", 404
    store = await asyncio.to_thread(_store, app)
    row = await asyncio.to_thread(store.get, oid)
    if row is None:
        try:
            status, offer = await asyncio.to_thread(_ask, app, "GET", f"/{oid}")
        except OSError:
            return None, UNREACHABLE, 503
        if status != 200:
            return None, "This offer has expired. Ask again.", 404
        await asyncio.to_thread(store.put, oid, offer)
        row = await asyncio.to_thread(store.get, oid)
    username, ok = await _may_see(request, row["agent"])
    if not ok:
        return None, "This offer has expired. Ask again.", 404
    if to == "checkout" and await asyncio.to_thread(store.may_buy, row, username):
        return None, "This is on hold for now. Open the chat and check.", 409
    body = {"variant": variant, "to": to} if variant or to != "checkout" else None
    if body and not variant:
        del body["variant"]
    try:
        status, got = await asyncio.to_thread(_ask, app, "POST", f"/{oid}/checkout", body)
    except OSError:
        return None, UNREACHABLE, 503
    if status == 404:
        return None, "This offer has expired. Ask again.", 404
    if status == 429:
        return None, BUSY, 429
    url = got.get("url") if status == 200 else None
    if not url:
        return None, UNREACHABLE, 503
    if not to.startswith("policy:"):
        await asyncio.to_thread(store.opened, oid, username, variant, to)      # reading a policy is not opening the shop
    logger.info("shop: an offer was opened")                       # never the address
    return url, "", 200


async def go(request: web.Request) -> web.Response:
    url, text, status = await _open(request, request.match_info["id"])
    if not url:
        return _page(text, status)
    # A plain 302 with the header set as given: no URL class may tidy the address, Shopify's rule is "unchanged".
    return web.Response(status=302, headers={"Location": url, "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


async def open_offer(request: web.Request) -> web.Response:
    """The app's Buy button (12 Dec): on Android the installed app opens every address of its own inside itself, so a
    link to /shop/go reloaded Logos instead of reaching the shop. The button asks here for the shop's address and opens
    that itself. The address goes to the person's own browser only, as the redirect's did; never logged or stored.
    Optional JSON body {"variant": "<digits>", "to": "checkout" | "page"} from the sheet."""
    variant, to = "", "checkout"
    if request.can_read_body:
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("variant", ""), str) or not isinstance(body.get("to", "checkout"), str) or not TO.match(body.get("to", "checkout")) \
                or not re.fullmatch(r"\d{0,20}", body.get("variant", "")):
            return web.json_response({"error": "That did not work."}, status=400, headers={"Cache-Control": "no-store"})
        variant, to = body.get("variant", ""), body.get("to", "checkout")
    url, text, status = await _open(request, request.match_info["id"], variant, to)
    if not url:
        return web.json_response({"error": text}, status=status, headers={"Cache-Control": "no-store"})
    return web.json_response({"url": url}, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _reader_error(status: int) -> web.Response:
    if status == 429:
        return web.json_response({"error": BUSY}, status=429)
    if status == 400:
        return web.json_response({"error": NO_CHOICE}, status=400)
    return web.json_response({"error": "unavailable"}, status=503)


async def offer_detail(request: web.Request) -> web.Response:
    """The sheet's contents for one offer (12 Dec): pictures as gateway addresses, the reader's description and choices."""
    oid = request.match_info["id"]
    username, row, held = await _seen(request, oid)
    try:
        status, got = await asyncio.to_thread(_ask, request.app, "GET", f"/{oid}/detail")
    except OSError:
        return web.json_response({"error": "unavailable"}, status=503)
    if status == 404:
        return web.json_response({"expired": True})
    if status != 200:
        return web.json_response({"error": "unavailable"}, status=503)
    rating = got.get("rating") if isinstance(got.get("rating"), dict) else None
    return web.json_response({
        "name": got.get("name") or "", "shop": got.get("shop") or "",
        "images": [{"src": f"/api/v2/shop/offers/{oid}/img/{int(i['n'])}", "alt": str(i.get("alt") or "")}
                   for i in got.get("images") or [] if isinstance(i.get("n"), int) and 0 <= i["n"] < MAX_PICTURES],
        "description": got.get("description") or "", "features": [str(f) for f in got.get("features") or []],
        "rating": ({**rating, "text": _rating_text(rating)} if rating else None), "options": got.get("options") or [],
        "warnings": [str(w) for w in got.get("warnings") or []], "page": bool(got.get("page")), "held": held,
        "policies": [str(k) for k in got.get("policies") or [] if k in POLICY_LABELS],
        "variant": _variant(got.get("variant") or {}, held)})


async def offer_choose(request: web.Request) -> web.Response:
    """A picked colour or size: the reader asks Shopify for exactly that variant and answers its price and stock."""
    oid = request.match_info["id"]
    username, row, held = await _seen(request, oid)
    try:
        body = await request.json()
    except ValueError:
        body = None
    sel = body.get("selected") if isinstance(body, dict) else None
    if not isinstance(sel, list) or len(sel) > 3 or not all(
            isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(x.get("label"), str)
            and 0 < len(x["name"]) <= 80 and 0 < len(x["label"]) <= 80 for x in sel):
        return web.json_response({"error": NO_CHOICE}, status=400)
    try:
        status, got = await asyncio.to_thread(_ask, request.app, "POST", f"/{oid}/choose",
                                              {"selected": [{"name": x["name"], "label": x["label"]} for x in sel]})
    except OSError:
        return web.json_response({"error": "unavailable"}, status=503)
    if status == 404:
        return web.json_response({"expired": True})
    if status != 200:
        return _reader_error(status)
    return web.json_response({"variant": _variant(got.get("variant") or {}, held), "selected": got.get("selected") or [],
                              "options": got.get("options") or []})


async def offer_image(request: web.Request) -> web.Response:
    """One picture of an offer, passed on from the reader's own fetch from Shopify's CDN. Only a real picture type goes
    out, with headers that stop it being run as anything else."""
    oid = request.match_info["id"]
    n, w = request.match_info["n"], request.query.get("w", "480")
    if not n.isdigit() or int(n) >= MAX_PICTURES or not w.isdigit() or int(w) not in SIZES:
        raise _json_gone()
    await _seen(request, oid)
    try:
        status, ctype, data = await asyncio.to_thread(_ask_raw, request.app, "GET", f"/{oid}/img/{int(n)}?w={int(w)}")
    except OSError:
        raise _json_gone()
    ctype = ctype.split(";")[0].strip().lower()
    if status != 200 or ctype not in PICTURE_TYPES or not data:
        raise _json_gone()
    return web.Response(body=data, content_type=ctype, headers={
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Disposition": "inline", "Referrer-Policy": "no-referrer", "Cache-Control": "private, max-age=86400"})


def register(app: Any) -> None:
    app.router.add_get("/api/v2/shop/offers/{id}", offer_card)
    app.router.add_get("/shop/go/{id}", go)
    from gateway.auth.middleware import require_csrf
    app.router.add_post("/api/v2/shop/offers/{id}/open", require_csrf(open_offer))      # the app's api() sends the token
    app.router.add_get("/api/v2/shop/offers/{id}/detail", offer_detail)
    app.router.add_post("/api/v2/shop/offers/{id}/choose", require_csrf(offer_choose))
    app.router.add_get("/api/v2/shop/offers/{id}/img/{n}", offer_image)
