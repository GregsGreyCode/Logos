"""The record of what a person was shown to buy and whether they opened it (12 Dec).

``people_dir/shopping.db`` (mode 0600, its folder 0700), standard library only. One row per offer card shown: what it
was (name, shop, price, delivery), when, and when the person opened the Buy link. **No address is stored**: checkout
addresses (and the access keys in them) stay in the web reader's memory and are asked for again on each Buy. Every row
goes 30 days after it was made (Shopify's API terms: Merchant Data is not kept longer).

``CHECKS`` is where a later skill (a budget) says "not now": each function takes ``(offer_row, username)`` and returns a
sentence to hold the Buy button back, or nothing. Stage 1 has none.
"""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

KEEP_DAYS = 30
FILE = "shopping.db"
COLUMNS = ("id", "agent", "made_at", "title", "variant_title", "variant_id", "shop_name", "shop_domain", "price_minor",
           "currency", "delivery_minor", "delivery_by", "link_kind", "shown_at", "opened_at", "opened_by",
           "opened_variant", "opened_kind")
SCHEMA = """create table if not exists offers (
  id text primary key, agent text, made_at real, title text, variant_title text, variant_id text, shop_name text,
  shop_domain text, price_minor integer, currency text, delivery_minor integer, delivery_by text, link_kind text,
  shown_at real, opened_at real, opened_by text, opened_variant text, opened_kind text)"""

#: Later skills add a function here: (offer row, username) -> a sentence that holds the Buy button back, or None.
CHECKS: List[Callable[[Dict[str, Any], str], Optional[str]]] = []


def path_for(env: Mapping[str, str]) -> Path:
    from gateway.agent_runtime import people_dir
    return people_dir(env) / FILE


class Offers:
    def __init__(self, path: Any, clock: Callable[[], float] = time.time):
        self.path, self.clock = Path(path), clock
        old = os.umask(0o077)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with self._db() as db:
                db.execute(SCHEMA)
                have = {r["name"] for r in db.execute("pragma table_info(offers)")}
                for col in ("opened_variant", "opened_kind"):       # added 12 Dec: which variant, and checkout or the shop's page
                    if col not in have:
                        db.execute(f"alter table offers add column {col} text")
            self.path.chmod(0o600)
        finally:
            os.umask(old)

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.path), timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def put(self, oid: str, offer: Mapping[str, Any]) -> None:
        """Keep what the card showed (the reader's offer, without addresses). The first ``shown_at`` stays."""
        now = self.clock()
        row = {"id": oid, "agent": str(offer.get("agent") or ""), "made_at": float(offer.get("made_at") or now),
               "title": str(offer.get("title") or "")[:120], "variant_title": str(offer.get("variant_title") or "")[:80],
               "variant_id": str(offer.get("variant_id") or ""), "shop_name": str(offer.get("shop_name") or "")[:60],
               "shop_domain": str(offer.get("shop_domain") or ""), "price_minor": offer.get("price_minor"),
               "currency": str(offer.get("currency") or ""), "delivery_minor": offer.get("delivery_minor"),
               "delivery_by": str(offer.get("delivery_by") or ""), "link_kind": str(offer.get("link") or "shop_page"),
               "shown_at": now}
        with self._db() as db:
            db.execute("insert into offers (id, agent, made_at, title, variant_title, variant_id, shop_name, shop_domain, "
                       "price_minor, currency, delivery_minor, delivery_by, link_kind, shown_at) values "
                       "(:id, :agent, :made_at, :title, :variant_title, :variant_id, :shop_name, :shop_domain, :price_minor, "
                       ":currency, :delivery_minor, :delivery_by, :link_kind, :shown_at) "
                       "on conflict(id) do update set price_minor = :price_minor, delivery_minor = :delivery_minor, "
                       "delivery_by = :delivery_by, link_kind = :link_kind", row)
        self.prune()

    def get(self, oid: str) -> Optional[Dict[str, Any]]:
        with self._db() as db:
            r = db.execute("select * from offers where id = ?", (oid,)).fetchone()
        return dict(r) if r else None

    def opened(self, oid: str, username: str, variant: str = "", kind: str = "checkout") -> None:
        """The person opened the shop (``kind``: "checkout" or "page"), for ``variant`` (its number, "" = the card's own)."""
        with self._db() as db:
            db.execute("update offers set opened_at = ?, opened_by = ?, opened_variant = ?, opened_kind = ? where id = ?",
                       (self.clock(), username, str(variant or "")[:20], str(kind or "checkout")[:10], oid))

    def prune(self) -> int:
        with self._db() as db:
            return db.execute("delete from offers where made_at < ?", (self.clock() - KEEP_DAYS * 86400,)).rowcount

    def may_buy(self, offer: Dict[str, Any], username: str) -> str:
        """"" when the person may go ahead, else the first check's sentence."""
        for check in CHECKS:
            said = check(offer, username)
            if said:
                return str(said)
        return ""
