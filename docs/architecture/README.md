# Architecture notes

A living index of architectural decisions, constraints, and open questions.
Each entry captures the **why** behind a design choice, the tradeoffs we
accepted, and what we're still uncertain about — so the reasoning survives
context compactions and onboarding.

When you make a non-trivial design decision, add an entry here. When a
constraint or assumption is invalidated (e.g. OpenShell ships a feature
that changes the tradeoff calculus), update the entry rather than
deleting it.

## Entries

- [Who does what](./who-does-what.md): the two layers that handle a request (Logos's fixed code, and
  the agent with the model), the checks between them, the order a spoken request and a chat message
  are tried in, and how to see what happened to one. In plain words, for a household admin.
  What failed most, and why, counted from those records: [docs/failure-digest.md](../failure-digest.md).
- [Hermes API client](./hermes-client.md) — the upstream hermes v0.23.1 endpoints and
  SSE events `gateway/hermes_client.py` uses (with upstream file:line), and how Logos reaches port 8642 inside the sandbox
  (an `openshell forward service` per agent).

Notes about the v1 architecture are in [../archive/v1/architecture/](../archive/v1/architecture/).

## Style

- Lead with the decision, not the history.
- **Why:** one or two lines naming the constraint that forced the choice.
- **Tradeoffs:** what we gave up, honestly. Don't sell the decision.
- **Confidence:** which claims we can cite vs which are inference. Future
  readers should be able to tell what to verify.
- **Triggers to revisit:** what would make us change the decision.
