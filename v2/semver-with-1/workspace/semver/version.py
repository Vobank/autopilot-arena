"""The ``Version`` type: parsing, canonical text and SemVer 2.0 precedence."""

import re

_VERSION_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?"
)
_IDENT_RE = re.compile(r"[0-9A-Za-z-]+")


def _parse_prerelease(text):
    parts = []
    for ident in text.split("."):
        if not _IDENT_RE.fullmatch(ident):
            raise ValueError(f"empty or invalid prerelease identifier in {text!r}")
        if ident.isdigit():
            if len(ident) > 1 and ident[0] == "0":
                raise ValueError(f"leading zero in prerelease identifier {ident!r}")
            parts.append(int(ident))
        else:
            parts.append(ident)
    return tuple(parts)


def _parse_build(text):
    parts = text.split(".")
    if not all(_IDENT_RE.fullmatch(p) for p in parts):
        raise ValueError(f"empty or invalid build identifier in {text!r}")
    return tuple(parts)


class Version:
    """An immutable semantic version. Build metadata is ignored by ordering."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        object.__setattr__(self, "major", major)
        object.__setattr__(self, "minor", minor)
        object.__setattr__(self, "patch", patch)
        object.__setattr__(self, "prerelease", tuple(prerelease))
        object.__setattr__(self, "build", tuple(build))
        # A release outranks any prerelease of the same triple (flag 1 vs 0);
        # numeric identifiers rank below textual ones; longer lists rank higher.
        pre_key = tuple(
            (0, i, "") if isinstance(i, int) else (1, 0, i) for i in self.prerelease
        )
        object.__setattr__(
            self,
            "_key",
            (major, minor, patch, 0 if self.prerelease else 1, pre_key),
        )

    def __setattr__(self, name, value):
        raise AttributeError("Version is immutable")

    @classmethod
    def parse(cls, text):
        """Parse ``text``; raise ``ValueError`` if it is not a valid version."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, got {type(text).__name__}")
        m = _VERSION_RE.fullmatch(text)
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        return cls(
            int(major),
            int(minor),
            int(patch),
            _parse_prerelease(pre) if pre is not None else (),
            _parse_build(build) if build is not None else (),
        )

    def __str__(self):
        out = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            out += "-" + ".".join(str(i) for i in self.prerelease)
        if self.build:
            out += "+" + ".".join(self.build)
        return out

    def __repr__(self):
        return f"Version({str(self)!r})"

    def __hash__(self):
        return hash(self._key)

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key == other._key

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key < other._key

    def __le__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key <= other._key

    def __gt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key > other._key

    def __ge__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key >= other._key
