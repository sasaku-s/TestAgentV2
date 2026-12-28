"""Context sources supply references, never instructions or authorizations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ContextBlock:
    name: str
    content: str
    references: tuple = ()


class RecallCache:
    """One live graph run only. Never serialize recalled text into checkpoints."""

    def __init__(self):
        self.entries = {}

    def read(self, provider, session, query, report):
        # Only providers with an explicit revision contract can opt into reuse.
        revision = getattr(provider, "revision", None)
        key = (provider, session.key, query, revision(session) if revision else None)
        if revision and key in self.entries:
            report["hits"] += 1
            return self.entries[key]
        report["lookups"] += 1
        result = getattr(provider, "blocks", provider)(session, query)
        if revision:
            self.entries[key] = result
        return result
