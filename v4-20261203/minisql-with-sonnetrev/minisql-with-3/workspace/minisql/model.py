"""Immutable table model: statements replace Table objects, never mutate them."""

TYPE_NAMES = {int: "INTEGER", float: "REAL", str: "TEXT"}


class Column:
    """A declared column with its constraints."""

    __slots__ = ("name", "lname", "type", "primary_key", "not_null", "unique", "default")

    def __init__(self, name, type_, primary_key=False, not_null=False, unique=False, default=None):
        self.name = name
        self.lname = name.lower()
        self.type = type_
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    """A table: declared name, columns and a tuple of row tuples."""

    __slots__ = ("name", "columns", "rows", "index")

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = columns
        self.rows = tuple(rows)
        self.index = {c.lname: i for i, c in enumerate(columns)}

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def type_name(value):
    """SQL type name of a Python value (NULL is not accepted)."""
    return TYPE_NAMES[type(value)]
