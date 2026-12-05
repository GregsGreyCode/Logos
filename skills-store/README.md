# Logos skills

The skill store the Logos repository ships: skills written for a Logos household agent, in the layout Logos reads
(`index.json` and one `skills/<slug>/SKILL.md` per skill; docs/skills.md, "The skill store"). Each uses only the
tools Logos agents have, and asks before it writes or changes anything.

To use it, set one of these in the dashboard's environment (`~/.logos/.env`), restart the dashboard, then the agents:

    LOGOS_SKILLS_STORE_URL=/path/to/your/logos/checkout/skills-store
    LOGOS_SKILLS_STORE_URL=https://raw.githubusercontent.com/GregsGreyCode/Logos/v2/skills-store

Adding a skill: a folder with its `SKILL.md` (front matter `name` the same as the folder, and a one-line
`description`), a row in `index.json` with the same description, then `tests/unit/test_logos_skills_store.py`.
