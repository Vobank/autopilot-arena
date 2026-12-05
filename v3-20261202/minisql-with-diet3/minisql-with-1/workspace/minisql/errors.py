"""Exception types of minisql."""


class SQLError(ValueError):
    """Lexical or syntax error; carries 1-based ``line`` and ``column``."""

    def __init__(self, line, column, message):
        super().__init__(f"{line}:{column}: {message}")
        self.line = line
        self.column = column
        self.message = message


class ExecutionError(Exception):
    """Any failure that happens after a statement was parsed successfully."""
