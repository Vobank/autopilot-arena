"""Table schema and storage objects."""


class Column:
    __slots__ = ("name", "type", "pk", "nn", "unique", "default")

    def __init__(self, name, type, pk=False, nn=False, unique=False, default=None):
        self.name = name
        self.type = type
        self.pk = pk
        self.nn = nn or pk
        self.unique = unique or pk
        self.default = default


class Table:
    """Schema is immutable; `rows` (a list of tuples) is only ever replaced, never mutated."""

    def __init__(self, name, columns):
        self.name = name
        self.columns = columns
        self.rows = []
        self._index = {c.name.lower(): i for i, c in enumerate(columns)}

    def index(self, name):
        return self._index.get(name.lower())
