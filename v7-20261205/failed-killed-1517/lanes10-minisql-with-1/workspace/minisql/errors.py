"""Exception types raised by minisql."""


class SQLError(ValueError):
    """Lexical or syntax error; carries a 1-based ``line`` and ``column``."""

    def __init__(self, message, line=1, column=1):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column


class ExecutionError(Exception):
    """Any failure that is not a lexical or syntax error."""
