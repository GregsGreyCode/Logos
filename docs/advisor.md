# Advisor: ask Claude, with the person's yes first

Story A1 (the design is the "Advisor" tab of the Logos spec doc). Each person's own agent can ask
Claude one question at a time. The household agent never can. The brain stays local: agents still
run only on the local model, and the only thing that leaves the house is a question the agent wrote
for the purpose, that passed the filter, and that its person approved word for word.

## How a question travels

1. The agent calls `ask_advisor(question, kind, model?)`. `kind` is writing, research, planning,
   coding, document or quick; `souls/_shared/advisor.md` teaches it to write questions with no
   names, no "my", nothing from the brain.
2. **The filter** (`web_service.Filter`, shared with the web reader: the home-names list, emails,
   phone, card and account numbers, sort codes, postcodes, our own addresses, keys) plus dates of
   birth and a 6,000-character limit. A blocked question is never shown or sent; the agent gets
   the reason and rewrites it.
3. **The person approves** on the dashboard's **Advisor** screen: the exact text, the model
   (Haiku 5.5, Sonnet 5.5, Opus 5.5), the most it can cost and the budget left. Send or Decline.
   Only the person the question belongs to can decide. Whoever manages budgets (`advisor_budgets`: whoever
   manages Logos, or a household admin for their household) sees another person's Advisor as figures
   only: the budget, counts, cost and budget asks, never the questions or answers.
4. **Claude answers** (official Anthropic SDK 2.5.0, one Messages call, the fixed system prompt
   "You are helping someone at home. Answer the question; you do not know who they are.", web
   search only for research on Sonnet or Opus, server-side refusal fallback on).
5. **The answer** goes to the log and back to the agent, marked as reference material.

`ask_advisor` waits up to 4 minutes for the decision (hermes allows 5). After that the agent gets
"waiting for approval" and an id, and fetches the answer later with `advisor_answer(id)`. A
question nobody decides expires after 24 hours and costs nothing. `advisor_budget()` shows spent,
limit and left.

## Asking Claude yourself

The **Claude Advisor** screen is in everyone's menu (7 Dec). At its top is **Ask Claude**: type a question, pick the
model, tick "Let it search the web" if it should (Sonnet and Opus only), and press **Send to Claude**. Pressing Send is
the yes, so there is no second step. The same checks are made as for an agent's question (the household's names, dates
of birth and the length are stopped before anything leaves), it comes out of your own monthly budget, and the answer
appears under "Asked so far" on that screen. It is not posted to your chat and your agent does not see it.

Asking is Claude only. An answered question under "Asked so far" has **Compare with the local model**: the same
words then go to the house's own model, in one call with no agent, no tools and no memory, waiting its turn behind the
agents' replies. Its answer appears beside Claude's, with how long it took. The local answer is not kept.

Whoever manages budgets has "Budgets you look after" beside their own budget on the same screen.

## Budget and log

$20 per person per calendar month (UK time), from the costs Claude reports (tokens per model and
$0.01 per web search). Before sending, the service works out the most the request could cost
(16,000 output tokens per call; a research question with search is priced for up to four calls,
each with five searches and their results read back) and refuses if that would go past what is left.
A research question stops early rather than start a call that could pass that figure. A question
being sent counts at its most until its real cost is known, so two approvals at once cannot both
spend the same money. A send that fails part-way keeps the cost of the calls that did finish, and
one cut off by a restart is marked failed and counted at its most (it may have been charged).
Every request, its approver, model, answer and cost stays in the log for 180 days.

**Asking for more (A3).** The agent's `request_more_budget(reason)`, or "Ask the Household Admin for more" on the
person's Claude Advisor screen, asks the admin (`advisor: {admin: true}`, the Household Admin). They answer **raise 10**
(any amount up to $200), **reset** (this month's spending counts from zero again) or **no** (a bare
"no" goes to the budget request only when no question of their own is also waiting), in their
Claude Advisor room. The "Budgets you look after" part of the Claude Advisor screen raises by **+$5**, **+$10**,
**+$25** or **Other…** (any amount from $1 to $200, the advisor's `RAISE_MIN`/`RAISE_MAX`, sent to the dashboard
as `raise_limits`), with **Reset** and **Decline** beside them; every amount goes through the same budget call and
the same checks below. (The Claude Advisor Matrix room is not shown in the Logos chat; its replies still work.)
Every change is in the budget log, with who made it.
The default goes back to $20 on the 1st.

**Who may change a budget (4 Dec).** On the dashboard: whoever manages Logos, for anyone (their own too); a household
admin, for the people of their own household, their own budget included. The dashboard checks this (`advisor_budgets` for the person's household, `dashboard_api.py`
`_advisor_budget_ok`) and passes the change to the advisor with who made it and what was checked (`checked`:
`logos` or `household`); only the dashboard holds the advisor's dashboard token, so that is the one door. The
advisor's log line says "by sam (their household admin)". The screen lists only the budgets the signed-in person may
change (the dashboard asks the advisor for everyone's figures with `?everyone=1` and keeps theirs). In Matrix, only
the one admin set with `advisor: {admin: true}` in an agent definition answers **raise**, **reset** or **no**, as
before; the budget asks are posted in that admin's room.

## Approving from Matrix (A2)

The advisor has its own Matrix account, `@advisor`, made on the first `up`, with one private,
invite-only, unencrypted room per person called "Claude Advisor" (unencrypted by decision: it only ever
holds text already approved for Claude, on our own server, reached over Tailscale). Each waiting
question is posted there once (a post that fails, say while the server restarts, is tried again a
minute later): the exact text, the model, the most it can cost and the budget left.
The person replies **send**, **no**, or **send haiku / sonnet / opus**; with several waiting, they
add the request id ("send 1a2b3c4d"). The answer is posted back. Only the person's own Matrix
account (the first of their agent's `matrix.allowed_users`) is listened to; their agent, other
people and anything else in the room are ignored. The login and room ids are in
`~/.config/logos/advisor-matrix.json` (0600). If Matrix is not running, approval stays on the
dashboard.

## Running it

- Service `gateway/advisor_service.py`, container `logos-advisor` (image `logos-advisor:1` from
  `infra/advisor`, built on first use), port 8100: MCP for agents, `/approvals/*` for the dashboard
  (its own token in `~/.config/logos/advisor-dashboard-token`). Read-only, uid 1000, no
  capabilities, 256 MB, its own network.
- **The key**: `~/.config/logos/advisor.env` on the server, one line `ANTHROPIC_API_KEY=...`, mode
  0600, given to the container with `--env-file`. A key for Logos only, with a monthly spend limit
  of $45 on the Anthropic account as a backstop. Without the file the advisor runs and says no key
  is set up; nothing can be sent.
- Agents opt in with `advisor: {enabled: true, person: alex}`; the sandbox rule `advisor` lets only
  the three tools through.
- **Names the filter knows** come from `~/.config/logos/home-names.txt` and each brain's `people/`
  pages. A name that is only in a calendar or an email (a friend, a relative) is not on it until it
  is added there; the preview is the backstop.

**Turned off in Settings › Permissions (4 Dec).** Whoever manages Logos can turn an agent's "Ask Claude" off there
(Model & compute; docs/permissions.md). Logos writes `permissions.json` beside the advisor's config and the
advisor reads it at each call: it refuses new questions and requests for more budget from that agent, with no
restart. Answers already approved can still be fetched, and the person's own Advisor screen is untouched.
