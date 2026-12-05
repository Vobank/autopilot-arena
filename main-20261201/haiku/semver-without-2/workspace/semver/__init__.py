"""semver: semantic versioning (SemVer 2.0.0) with precedence and range matching."""

from .ranges import max_satisfying, satisfies
from .version import Version, sort_versions

__all__ = ["Version", "max_satisfying", "satisfies", "sort_versions"]
