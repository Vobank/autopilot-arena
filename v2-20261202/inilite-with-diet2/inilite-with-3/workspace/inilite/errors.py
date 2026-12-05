"""Exception types."""


class ParseError(ValueError):
    """Syntax error in the document; ``line`` and ``column`` are 1-based."""

    def __init__(self, message, line, column):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column


class InterpolationError(Exception):
    """Bad ``$`` syntax, missing key or reference cycle."""
