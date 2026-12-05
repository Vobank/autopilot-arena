"""semver: semantic versioning (SemVer 2.0 precedence and npm-style ranges).

Standard library only.
"""

from .ranges import max_satisfying, satisfies
from .version import Version, sort_versions

__all__ = ["Version", "satisfies", "max_satisfying", "sort_versions"]
