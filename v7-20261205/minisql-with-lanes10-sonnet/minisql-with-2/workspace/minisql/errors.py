"""Exception types for minisql."""


class SQLError(ValueError):
    """Lexical or syntax error; ``line`` and ``column`` are 1-based."""

    def __init__(self, line, column, message):
        super().__init__("%d:%d: %s" % (line, column, message))
        self.line = line
        self.column = column
        self.message = message


class ExecutionError(Exception):
    """Any failure that is not a lexical or syntax error."""
