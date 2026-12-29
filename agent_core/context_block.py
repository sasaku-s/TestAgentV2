"""Context sources supply references, never instructions or authorizations."""

from dataclasses import dataclass
from typing import Callable, Protocol

from .session import Session


@dataclass(frozen=True)
class ContextBlock:
    name: str
    content: str
    references: tuple = ()


class RecallProvider(Protocol):
    def blocks(self, s: Session, text: str) -> list[ContextBlock]: ...


class VersionedRecall(RecallProvider, Protocol):
    def revision(self, s: Session) -> object: ...


class Organizer(Protocol):
    def instructions(self, s: Session) -> str: ...
    def collect(
        self, s: Session, suggestions: list, sources: dict[int, tuple[str, str]]
    ) -> int: ...


RecallSource = RecallProvider | Callable[[Session, str], str]
ContextSource = Callable[[Session], str | ContextBlock | list[ContextBlock]]


class RecallCache:
    """One live graph run only. Never serialize recalled text into checkpoints."""

    def __init__(self):
        self.entries = {}

    def read(self, provider: RecallSource, session, query, report):
        # Only providers with an explicit revision contract can opt into reuse.
        revision = getattr(provider, "revision", None)
        key = (
            id(provider),
            session.key,
            query,
            revision(session) if revision else None,
        )
        if revision and key in self.entries:
            report["hits"] += 1
            return self.entries[key]
        report["lookups"] += 1
        result = getattr(provider, "blocks", provider)(session, query)
        if revision:
            self.entries[key] = result
        return result
