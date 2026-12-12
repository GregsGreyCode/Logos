# Finding things to buy

Your agent looks in online shops (Shopify) and gives you up to three Buy cards. You tap Buy, check the price and
delivery on the shop's own checkout, and pay there. Logos buys nothing, never holds card details or shop logins, and
never changes the checkout address Shopify gives.

```
you ask --> agent --find_product--> web reader --> Shopify (search words, country, price cap)
agent's answer: [Buy Example Kettle](#/buy/of_<id>)  -->  chat card from Logos's record  -->  Buy  -->  /shop/go/<id>  -->  the shop's checkout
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
- **The card** (`gateway/ui/util.js`, `offerCard`) shows only what Logos's record says: name, price, shop, delivery. A
  price older than ten minutes is checked again when the card is shown; if that fails it shows the time it was last
  checked. A sold-out offer has no Buy button.
- **Buy** goes to `/shop/go/<id>` on Logos, which asks the reader for the checkout address and redirects with no
  referrer. The address is sent unchanged, every query parameter included. The first choice is the `checkout_url` in the
  search result, then (only now) `create_checkout` on Shop MCP, then the product page (the button then says View).
  Only an address on the shop's own domain, the host of its public address or `*.myshopify.com`, over `https`, with
  a `/buy/` path carrying the variant (or a `/checkouts/` path) is passed on.
- **The record** (`gateway/shop_offers.py`, `shopping.db` in the people folder, mode 0600): what was shown and when
  the Buy link was opened. No address. Every row goes after 30 days.
- `read_page` refuses shop cart, buy and checkout paths.
- **The log** says how many options were found, never the query, an address or a token.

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
