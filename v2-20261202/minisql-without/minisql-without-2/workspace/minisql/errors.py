"""Exception types."""


class SQLError(ValueError):
    """Lexical or syntax error; carries a 1-based line and column."""

    def __init__(self, message, line=1, column=1):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column


class ExecutionError(Exception):
    """Any non-syntax failure."""
