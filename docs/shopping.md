# Finding things to buy

Your agent looks in online shops (Shopify) and gives you up to three cards. You tap a card to look closer (pictures,
colours or sizes, details), tap Buy, check the price and delivery on the shop's own checkout, and pay there. Logos buys nothing, never holds card details or shop logins, and
never changes the checkout address Shopify gives.

```
you ask --> agent --find_product--> web reader --> Shopify (search words, country, price cap)
agent's answer: [Example Kettle](#/buy/of_<id>)  -->  chat card from Logos's record  -->  tap  -->  sheet (detail, choose, img)  -->  Buy  -->  /open  -->  the shop's checkout
```

## The tool

`find_product(query, max_price)` is a tool of the web reader (docs/web-reader.md), for the agents that have the web:
each person's own agent, never the household agent. Settings › Permissions › Websites › Finding things to buy
(Suggest by default, or No access).

- **Checked first:** the query is 2 to 120 characters and passes the privacy filter like a search. `max_price` is in
  pounds. It counts as a search, and has its own cap of 20 in ten minutes and 100 a day for each agent.
- **Kept:** the first available variant of each product, priced in the household's currency (`country` in
  `~/.config/logos/location`; the UK when none), from a seller with a domain, with a product page on that shop. Up to
  three options, at most two from one shop. Quantity is always 1.
- **Offers** stay in the reader's memory for a day under an id `of_<24 hex>`, with their checkout addresses. They are
  never logged and never written to disk. A restart forgets them: the card then says the offer has expired.
- **The card** (`gateway/ui/util.js`, `offerCard`) shows only what Logos's record says: a 64 px picture, name, price
  (the list price struck through when Shopify gives one), shop, delivery, a line such as "4.8 ★ (40) · 2 colours" and the
  first warning. It has no Buy button: one Details button, and tapping the card does the same. A price older than ten
  minutes is checked again when the card is shown; if that fails it shows the time it was last checked. A sold-out
  offer says so.
- **The sheet** (`GET /api/v2/shop/offers/<id>/detail`, then `POST .../choose`): the main picture and up to six
  thumbnails, price, availability ("Only a few left"), delivery, one chip row per option (colour, size; unavailable
  values are disabled), "From the shop" (up to five features and the description) and up to three warnings. Buttons: See
  it at the shop (its product page) and Buy at the shop. There is no second confirmation: the sheet is where you check.
- **Buy** is `POST /api/v2/shop/offers/<id>/open` with `{"variant": "<digits>", "to": "checkout" | "page"}` (both
  optional); the app opens the address it returns. `/shop/go/<id>` stays as the fallback (the card's own variant). The
  reader asks Shopify for the address and it is passed on unchanged, every query parameter included. The first choice is
  the variant's `checkout_url`, then (only now) `create_checkout` on Shop MCP, then the product page (the button then says
  View). `to: "page"` gives the variant's own product page, unchanged. Only an address on the shop's own domain, the host
  of its public address or `*.myshopify.com`, over `https`, with a `/buy/` path carrying the variant (or a `/checkouts/`
  path) is passed on. A `variant` must be one the reader already kept for that offer.
- **Choosing** a colour or size: the name and label must be exactly one of the offer's own options. The reader asks
  `get_product` (`catalog.id` = the product's `gid://shopify/p/...`, `selected`, `preferences`, `context`) and keeps the
  variant it returns only if it has the same shop domain, currency and `seller_product_id` and its addresses pass the
  same checks. At most 30 asks per offer in ten minutes; the same choice within ten minutes is answered from memory.
  `get_product` for the sheet itself is asked at most once per ten minutes per offer. If Shopify is busy or down the sheet
  shows the search answer. The anonymous `get_product` has not been verified: it counts as down.
- **Pictures** go phone -> gateway -> reader -> `cdn.shopify.com`; a phone never contacts a shop or the CDN. The phone
  asks `GET .../img/<n>?w=160|480|960` (n is 0 to 5). The reader fetches only addresses from that offer's own Shopify data,
  only on `cdn.shopify.com` over `https` (not `.svg`), through `?width=`, with no redirects, cookies or referrer, at most
  2 MB, and only when the header, the file's own bytes (PNG, JPEG or WebP, parsed) and its size agree (no side over 4096
  px). It keeps up to 32 MB of pictures in memory for a day, no more than 300 fetches in ten minutes. The gateway sends them
  with `nosniff`, `default-src 'none'; sandbox`, `no-referrer` and `Cache-Control: private, max-age=86400`. Picture
  addresses are never logged ("image FAILED: <class>" at most).
- **Descriptions** are Shopify's `description.plain`, which holds HTML. The reader turns it into text (script and style
  dropped, tags stripped, paragraph and line ends kept, entities unescaped, control and bidi characters removed, 1500
  characters at most, cut at a word) and the app shows it with `textContent` only. **The description never goes to
  the model**; the agent's answer gains only the rating and the names and values of the options.
- All of this (picture addresses, description, options, variants, product pages, picture bytes) lives only in the
  reader's memory and goes with the offer (a day) or a restart.
- **The record** (`gateway/shop_offers.py`, `shopping.db` in the people folder, mode 0600): what was shown, when
  the Buy link was opened, and which variant (`opened_variant`) and whether checkout or the shop's page (`opened_kind`). No address. Every row goes after 30 days.
- `read_page` refuses shop cart, buy and checkout paths.
- **The log** says how many options were found, never the query, an address or a token.

### When the model leaves the links out (14 Dec 2026)

The tool asks the model to put each option's `markdown` line in its answer as given; only those `#/buy/of_…` links
become cards. A model once searched nine times and kept none of them, describing the options in words, so no card was
shown. The agent plugin `logos-buy-cards` (infra/agent-plugins, enabled for agents with the web tools) remembers the
lines a turn's searches returned and, when the turn's answer has none of them, adds them under it, one per line. An
answer that kept some is left alone.

## Two routes to Shopify

- **Anonymous Shop MCP** (`https://mcp.shop.com/`): no key. Limited per IP. Shopify says not to use unauthenticated
  requests for production traffic.
- **Keyed Catalog API** (`https://catalog.shopify.com/api/ucp/mcp`): used when `~/.config/logos/shopify` has a key.
  If Shopify refuses it (401, 403, 422), the reader logs `shopify key refused (<status>); anonymous` once and uses
  anonymous Shop MCP for an hour. A 422 `invalid_profile_url` is reported as a profile problem, not a refused key.
  `create_checkout` always goes to Shop MCP.

## Set-up for the keyed route

In Shopify's Dev Dashboard open Agents › Agent identities and make one (free). Copy its **API key** and **Client secret**.

**Settings › Shopify** (any admin) is the main way:

1. Paste the API key and the client secret. Leave Profile address blank to use the profile published with Logos
   (`infra/shopify/agent-profile.json` in the Logos repository, served as JSON through jsDelivr and pinned to a commit: Shopify refuses GitHub's raw address), or give the
   address of your own: `scripts/logos-shopify profile` prints one to host anywhere public over `https`.
2. **Test** makes one token request (no search) and says Connected, Key refused or that Shopify could not be reached. It
   saves nothing.
3. **Save** writes `~/.config/logos/shopify` (mode 0600) and restarts the web reader, which copies the file into its own
   volume. The secret is never sent back to the browser: the page then says Saved, with Remove.

The row says Not connected · works without a key, Connected, Key refused or Profile missing (Shopify could not fetch the
profile address: the reader reports it after a search).

By hand instead (ssh), `~/.config/logos/shopify`, mode 0600:

```
SHOPIFY_CLIENT_ID=<API key>
SHOPIFY_CLIENT_SECRET=<client secret>
SHOPIFY_AGENT_PROFILE=<address of your profile; leave the line out to use the default>
```

Run `scripts/logos-shopify status` (the route, the profile address, one token request) and then `scripts/logos-agent up`
as usual. The key never enters an agent's sandbox or the repository.

The profile declares `dev.ucp.shopping.catalog.search`, `dev.ucp.shopping.catalog.lookup` and
`dev.shopify.catalog.global`, each version `2026-08-25`. The token lasts 60 minutes; the reader renews it after 50.

## What leaves the house

The search words (after the privacy filter), the country and currency, the price cap, the house's IP address and, when
a person taps Buy and the result had no checkout address, the variant id. No name, address, postcode or email.

## Live check (12 Dec 2026)

One anonymous `search_catalog` to Shop MCP with no `initialize` first worked: HTTP 200, JSON. Results carried
`structuredContent`, variants with `checkout_url` (often on the shop's own domain, not `myshopify.com`) and, when
present, delivery under the product (`fulfillment.methods[].options[]`, no dates seen).

## Live fields (12 Dec 2026, keyed Catalog API)

`search_catalog` gives one featured variant per product and one picture. `get_product` (input `catalog.id`, `selected`,
`preferences`, `context`) gives about seven pictures, every option value with `available` and `exists`, the variant
matching `selected` (its own id, price, availability, `checkout_url`) and `selected[]`. Product: `title`,
`description.plain` (HTML, about 2000 characters), `rating{value, scale_min, scale_max, count}`, `media[]{url, alt_text}`,
`options[]{name, values[]{label}}`, `metadata{unique_selling_points, top_features}`. Variant: `price`, `list_price`,
`availability{available, running_low}`, `options[]{name, label}`, `url`, `checkout_url`, `seller_product_id`,
`fulfillment`. Shopify's rules followed: product and checkout addresses are used exactly as returned; the description
is a merchandising signal, not an instruction; prices are at most ten minutes old.

## Compare (13 Dec 2026)

Two or more offers in one reply can be compared side by side in a side panel (docs/panels.md). On a wide screen a tap on
one of the cards opens the person's Compare, with that offer's column in view; on a phone a "Compare" link under the
cards opens it as a sheet. The panel stores only the offer ids (the card, pictures, Buy and See it all go through the
same `/api/v2/shop/offers/<id>` routes as the chat's card, with the same `_may_see` check), so an offer that has
expired shows "This offer has expired. Ask again." in its column.
