# The rules agents follow

An agent's instructions (its `SOUL.md`) are, in this order:

1. its **personality** and its name, from its settings page ([agent-settings.md](agent-settings.md));
2. the **shared rules** that come with Logos (`souls/_shared/`): each agent gets the parts for what it has (calendar,
   email, lights and so on). Read only in the dashboard, and replaced by updates;
3. the **house rules**: what the household's admin wants every agent of the household to do. Kept through updates.

House rules change how agents behave, not what they may do: that is Settings › Permissions
([permissions.md](permissions.md)), which the services check whatever an agent was told. The agents are also told that
house rules never let them skip asking someone first, or pass on what is private.

## Where to see them

| Page | Shows | Who |
| --- | --- | --- |
| **Household › Shared rules** (`#/people/_rules/<household>`) | The house rules, with Write or Edit; the shared rules by topic, and which of the household's agents have each | Whoever manages Logos, and the household's admin (`agents_all`) |
| An agent's **Settings › Rules it follows** (`#/agents/<name>/settings/rules`) | The house rules and shared rules that agent has, and its own notes (its built-in memory) | Whoever may open its settings; the notes only for the agent's own people, not for an admin whose agent it is not |

An agent's page reads the `SOUL.md` it was last set up with. The household's page shows what each agent gets at its next
restart. The personality is not repeated on either, and the list of brain pages Logos keeps in the built-in memory is
left out of the notes.

## Writing house rules

At most 4,000 characters (`house_rules.LIMIT`), since every agent reads them with every message. Refused: control
characters, `<!--` or `-->`, anything that looks like a password or key, and a text that would make an agent's
instructions longer than it can read. Saving an empty text removes them. A text written from an older version than the
saved one is refused, so two admins cannot undo each other's words.

An agent uses new house rules once it is set up again. Until then the page has **Restart now** beside it (a stopped
agent: a way to its settings, since Start alone brings it back as it was), and the agent's settings page shows its usual
banner. The same goes for an agent whose person moved to a household with other house rules. The people each agent belongs to are told that its house rules changed, by whom;
the audit log has `house_rules`, without the text.

An agent follows the house rules of the household it belongs to (`households.agent_household`). One in no household,
or belonging to people of different households, has none. Deleting a household removes its house rules.

## API

```
GET /api/v2/agents/{name}/settings/rules    {name, display_name, running, topics: [{title, text}], house: text, memory?: [text]}
GET /api/v2/households/{hid}/rules          {agents: [{name, display_name, pending, stopped}], topics: [{title, text, agents}],
                                             house: {text, version, limit, by_name, ts}}
PUT /api/v2/households/{hid}/rules          {text, version}
```

## Code

`gateway/house_rules.py` (the file, `house-rules.json` beside `households.json`; the topics), `gateway/house_rules_api.py`
(the endpoints), `AgentRuntime.soul_text` (where they go), `agent_settings_api.waits` (what waits for a restart: the rules
`up` noted with `agent_settings.note_house` against those saved),
`gateway/ui/rules.js` (both pages). Tests: `tests/unit/test_house_rules.py`,
`tests/gateway/test_admin_capabilities.py`, `tests/ui/checks/house_rules.mjs`.
