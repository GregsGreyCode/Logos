"""The chat's Buy cards and the Buy button (12 Dec).

``GET /api/v2/shop/offers/<id>`` gives the card its contents from the web reader's own record (never from what the
model wrote): name, shop, price, delivery, whether it is still there. ``GET /shop/go/<id>`` is where the Buy button
goes: it checks the person may see the offer, asks the reader where to send them, notes that they opened it
(gateway/shop_offers.py, 30 days, this machine only) and redirects with no referrer, so the house's own address never
reaches a shop. The checkout address is passed on exactly as Shopify gave it and is never logged or stored.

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


def _ask(app: web.Application, method: str, path: str) -> Tuple[int, Dict[str, Any]]:
    """Blocking: the reader's answer. OSError when it cannot be reached."""
    base, token = _reader(app)
    req = urllib.request.Request(base + path, method=method, data=b"" if method == "POST" else None,
                                 headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        app.pop("shop_reader", None)
        raise OSError(type(e).__name__)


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


def card(offer: Dict[str, Any], held: str) -> Dict[str, Any]:
    cur = str(offer.get("currency") or "")
    variant = str(offer.get("variant_title") or "")
    if variant == "Default Title":
        variant = ""
    cost = offer.get("delivery_minor")
    delivery = "Delivery shown at checkout" if cost is None else (
        "Delivery " + sa.money(cost, cur) + (f" · by {_day(offer.get('delivery_by') or '')}" if _day(offer.get("delivery_by") or "") else ""))
    checked = ""
    if offer.get("checked_at"):
        checked = dt.datetime.fromtimestamp(float(offer["checked_at"])).strftime("%H:%M")
    available = offer.get("available") is not False
    return {"name": offer.get("title") or "", "variant": variant, "shop": offer.get("shop_name") or "",
            "price": sa.money(offer.get("price_minor"), cur), "price_minor": offer.get("price_minor"), "currency": cur,
            "delivery": delivery, "warning": offer.get("warning") or "", "available": available,
            "stale": bool(offer.get("stale")), "checked": checked, "link": offer.get("link") or "shop_page",
            "held": held, "buy": available and not held}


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


async def _open(request: web.Request, oid: str) -> Tuple[Optional[str], str, int]:
    """(the shop's address, "", 200), or (None, what to tell the person, status). Shared by the redirect and the
    app's own Buy button."""
    app = request.app
    if not OFFER.match(oid):
        return None, "This offer has expired. Ask again.", 404
    store = await asyncio.to_thread(_store, app)
    row = await asyncio.to_thread(store.get, oid)
    if row is None:
        try:
            status, offer = await asyncio.to_thread(_ask, app, "GET", f"/{oid}")
        except OSError:
            return None, "The shop could not be reached. Try again in a few minutes.", 503
        if status != 200:
            return None, "This offer has expired. Ask again.", 404
        await asyncio.to_thread(store.put, oid, offer)
        row = await asyncio.to_thread(store.get, oid)
    username, ok = await _may_see(request, row["agent"])
    if not ok:
        return None, "This offer has expired. Ask again.", 404
    if await asyncio.to_thread(store.may_buy, row, username):
        return None, "This is on hold for now. Open the chat and check.", 409
    try:
        status, body = await asyncio.to_thread(_ask, app, "POST", f"/{oid}/checkout")
    except OSError:
        return None, "The shop could not be reached. Try again in a few minutes.", 503
    if status == 404:
        return None, "This offer has expired. Ask again.", 404
    if status == 429:
        return None, "The shop is busy. Try again in a few minutes.", 429
    url = body.get("url") if status == 200 else None
    if not url:
        return None, "The shop could not be reached. Try again in a few minutes.", 503
    await asyncio.to_thread(store.opened, oid, username)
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
    that itself. The address goes to the person's own browser only, as the redirect's did; never logged or stored."""
    url, text, status = await _open(request, request.match_info["id"])
    if not url:
        return web.json_response({"error": text}, status=status, headers={"Cache-Control": "no-store"})
    return web.json_response({"url": url}, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})




def register(app: Any) -> None:
    app.router.add_get("/api/v2/shop/offers/{id}", offer_card)
    app.router.add_get("/shop/go/{id}", go)
    app.router.add_post("/api/v2/shop/offers/{id}/open", open_offer)
