# An example skill store

A small catalogue in the layout Logos reads (`docs/skills.md`, "The skill store"): `index.json` and one
`skills/<slug>/SKILL.md` per skill. The five skills here are generic and harmless; they are for trying the store
page, and as a starting point for a store of your own.

The real store Logos ships is `skills-store/` at the top of the repository ("Logos skills"); this one stays as
the example.

To try it, set this in the dashboard's environment (`~/.logos/.env`) and restart the dashboard:

    LOGOS_SKILLS_STORE_URL=/path/to/logos/docs/skills-store-example

For a real store, put the same two things in any git repository or on any web server and give its https address,
for example the address its raw files are served from.
