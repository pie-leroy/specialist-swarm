"""Minimal in-memory stand-in for the parts of the Anthropic client used by santa/."""

from types import SimpleNamespace


class FakeAgents:
    def __init__(self):
        self.store: dict[str, SimpleNamespace] = {}
        self.calls: list[tuple[str, dict]] = []

    def create(self, **kwargs):
        self.calls.append(("create", kwargs))
        agent = SimpleNamespace(
            id=f"agent_{len(self.store) + 1}",
            version=1,
            model=kwargs["model"],
            system=kwargs.get("system"),
            multiagent=_as_multiagent(kwargs.get("multiagent")),
        )
        self.store[agent.id] = agent
        return agent

    def retrieve(self, agent_id):
        return self.store[agent_id]

    def update(self, agent_id, *, version, **kwargs):
        self.calls.append(("update", {"id": agent_id, "version": version, **kwargs}))
        agent = self.store[agent_id]
        assert agent.version == version, "optimistic concurrency violated"
        for field in ("model", "system"):
            if field in kwargs:
                setattr(agent, field, kwargs[field])
        if "multiagent" in kwargs:
            agent.multiagent = _as_multiagent(kwargs["multiagent"])
        agent.version += 1
        return agent


def _as_multiagent(raw):
    if raw is None:
        return None
    predefined = [SimpleNamespace(**a) for a in raw["subagents"]["predefined_agents"]]
    return SimpleNamespace(subagents=SimpleNamespace(predefined_agents=predefined))


class FakeClient:
    def __init__(self):
        self.beta = SimpleNamespace(agents=FakeAgents())
