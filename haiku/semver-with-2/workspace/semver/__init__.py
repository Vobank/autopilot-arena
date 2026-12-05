"""semver: semantic versioning (SemVer 2.0) with node-style ranges. Standard library only."""

from .ranges import satisfies
from .selection import max_satisfying, sort_versions
from .version import Version

__all__ = ["Version", "satisfies", "max_satisfying", "sort_versions"]
