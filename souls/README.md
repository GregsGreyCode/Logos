# Souls

A soul is the persona text an agent starts from: who it is and how it talks. Logos builds each
agent's `SOUL.md` when the agent is created or restarted (`scripts/logos-agent up`, a deploy, or
Restart now on the agent's Settings page), in `AgentRuntime.soul_text` (`gateway/agent_runtime.py`).

## Where the persona comes from

- **The person's own soul**, if the agent's people wrote one on its Settings page (Personality): kept
  on the machine in `~/.config/logos/agents/<name>/soul.md`, never in the repo
  (`agent_settings.own_soul`; see [docs/agent-settings.md](../docs/agent-settings.md)).
- Otherwise **the file the agent's definition names**, `soul:` in `agents/<name>.yaml`:
  - `general/soul.md`: a person's own agent;
  - `household/soul.md`: a household's shared agent (also used for each new household's agent).

Write in the second person ("You are …"), short and plain. No household's names or details: the repo
is public, and the agent learns its people from its brain and settings.

## The shared rules (`_shared/`)

`_shared/*.md` are the rules every agent follows: brain filing (`brain.md`), honesty and checking
(`judgement.md`), and one file per feature (calendar, house, lists, mail, web, noticeboard, speaker,
advisor and so on). An agent gets only the parts its features call for: `soul_text` appends
`brain.md` and `judgement.md` always, and each feature's file only when that feature is on for the
agent. They are not editable from the dashboard.

`judgement.md` holds the standing rule on typos and mishearings (7 Dec): every message may be
misspelt, misheard or cut off; do the clearly most likely, easy-to-undo reading and say what was
done; ask one short question first when it could mean two things or is hard to undo. Per-message
notes for speech (the speaker, voice notes) come from Logos, not from here (docs/speaker.md, docs/voice-notes.md).

## Changing a soul

A change to any of these files reaches an agent at its next restart (`scripts/logos-agent up <name>`
or a deploy); nothing is hot-reloaded. The Settings page shows "Applies when it restarts" for a
saved personality that is not running yet.

`general/soul.manifest.yaml` is a v1 leftover: no v2 code reads it.
