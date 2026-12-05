"""Table and column definitions."""
from collections import namedtuple

Column = namedtuple("Column", "name type primary_key not_null unique default")


class Table:
    """A table. Instances are never mutated; statements build new ones."""

    __slots__ = ("name", "columns", "rows")

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = tuple(columns)
        self.rows = list(rows)  # list of tuples

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)

    def column_index(self, name):
        lowered = name.lower()
        for i, c in enumerate(self.columns):
            if c.name.lower() == lowered:
                return i
        raise KeyError(name)
