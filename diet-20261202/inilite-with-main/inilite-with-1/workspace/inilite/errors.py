"""Exception types."""


class ParseError(ValueError):
    """Syntax error; ``line`` and ``column`` are 1-based."""

    def __init__(self, line, column, message):
        super().__init__(f"{line}:{column}: {message}")
        self.line = line
        self.column = column
        self.message = message


class InterpolationError(Exception):
    """Bad ``$`` syntax, missing key or reference cycle."""
