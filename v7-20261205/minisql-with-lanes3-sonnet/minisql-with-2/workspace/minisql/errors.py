"""Exception types raised by minisql."""


def position(text, offset):
    """Return the 1-based (line, column) of ``offset`` in ``text``."""
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, column


class SQLError(ValueError):
    """Lexical or syntax error; ``str(e) == "<line>:<column>: <message>"``."""

    def __init__(self, message, line, column):
        super().__init__("%d:%d: %s" % (line, column, message))
        self.message = message
        self.line = line
        self.column = column


class ExecutionError(Exception):
    """Any failure that happens while running a (syntactically valid) statement."""
