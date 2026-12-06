"""Exception types raised by minisql."""


class SQLError(ValueError):
    """Lexical or syntax error; ``line`` and ``column`` are 1-based."""

    def __init__(self, message, line=1, column=1):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column


class ExecutionError(Exception):
    """Any failure that is not a lexical or syntax error."""


def error_at(text, offset, message):
    """Build an SQLError positioned at character ``offset`` of ``text``."""
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return SQLError(message, line, column)
