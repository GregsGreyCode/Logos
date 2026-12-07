"""For every unit test: the permissions table works out whose table binds an agent from the agents' definitions
(gateway/permission_table.homes, 7 Dec), by default this checkout's own (agents/*.yaml). A test's agents are its own
("alex", or a "household" of its own), so here the definitions are looked for in an empty folder: an agent the test
did not define through its own people folder is bound by every table that names it, as before. A test of the rule
itself sets ``LOGOS_REPO`` in its env."""
import pytest


@pytest.fixture(autouse=True)
def _no_agents_of_this_checkout(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("LOGOS_REPO", str(tmp_path_factory.mktemp("no-agents")))
