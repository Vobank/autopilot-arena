"""Exception types."""


class SQLError(ValueError):
    """Lexical or syntax error with a 1-based position."""

    def __init__(self, message, line, column):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column


class ExecutionError(Exception):
    """Any non-syntax failure."""
