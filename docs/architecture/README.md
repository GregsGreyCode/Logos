# Architecture notes

- [Who does what](./who-does-what.md): the two layers that handle a request (Logos's fixed code, and the agent with
  the model), the checks between them, the order a spoken request and a chat message are tried in, and how to see
  what happened to one. In plain words, for a household admin.
- [Hermes API client](./hermes-client.md): the upstream hermes endpoints and events `gateway/hermes_client.py` uses,
  how Logos reaches the agent's port inside the sandbox, and the dashboard's own `/chat` path.

Decisions with their reasons are in [../adr/](../adr/).
