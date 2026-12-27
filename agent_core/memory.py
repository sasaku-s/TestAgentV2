class Memory:
    """Explicit, workspace/user scoped preferences. Only the host can edit them."""

    def __init__(self, store):
        self.store = store

    def remember(self, s, key, value):
        if not key.strip() or not value.strip():
            raise ValueError("empty memory")
        self.store.execute(
            "INSERT OR REPLACE INTO notes VALUES(?,?,?)", (s.owner, key, value)
        )

    def recall(self, s):
        return dict(
            self.store.execute(
                "SELECT k,v FROM notes WHERE owner=? ORDER BY k", (s.owner,)
            )
        )

    def forget(self, s, key):
        return bool(
            self.store.execute(
                "DELETE FROM notes WHERE owner=? AND k=?", (s.owner, key)
            )
        )
