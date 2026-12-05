"""Exception types raised by minisql."""


class SQLError(ValueError):
    """Lexical or syntax error; carries a 1-based ``line`` and ``column``."""

    def __init__(self, message, line, column):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column


class ExecutionError(Exception):
    """Any failure that is not a lexical or syntax error."""


def position(text, offset):
    """Return the 1-based (line, column) of a character offset in ``text``."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1
