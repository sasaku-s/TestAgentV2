"""保留现有 JSON 键名。旧 Chroma 记录可能缺少新的元数据。"""

from typing import Literal, TypedDict, get_args

Kind = Literal["profile", "preference", "habit", "fact", "project", "episode"]
State = Literal["active", "pending", "completed", "deferred", "archived"]
Scope = Literal["workspace", "global"]
KINDS = get_args(Kind)
STATES = get_args(State)
MODES = ("manual", "suggest", "auto")
MAX_CONTENT = 2000
MAX_CANDIDATES = 4
MAX_EXCERPT = 500
AUTO_THRESHOLD = 0.8
LEGACY_HITS = 15
RECENT_EPISODES = 2
SEMANTIC_HITS = 4


class MemoryRecord(TypedDict, total=False):
    id: str
    content: str
    kind: Kind
    state: State
    scope: Scope
    active: bool
    pinned: bool
    manual: bool
    review: bool
    importance: float
    updated: int
    created_at: int
    thread: str
    request: str
    origin: str
    distance: float
    uses: int
    score: float


def new_record(content: str, kind: Kind, **fields) -> MemoryRecord:
    return {
        "content": content,
        "kind": kind,
        "scope": "workspace",
        "state": "active",
        "importance": 0.5,
        "pinned": False,
        "review": False,
        "active": True,
        "manual": False,
        **fields,
    }
