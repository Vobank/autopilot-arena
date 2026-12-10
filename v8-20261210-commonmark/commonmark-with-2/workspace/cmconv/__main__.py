"""Command line: ``python -m cmconv [file]`` converts a file (or stdin) to HTML on stdout."""

import sys

from . import to_html


def main(argv=None):
    """Run the converter; returns a process exit status."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1 or args[:1] in (["-h"], ["--help"]):
        sys.stderr.write("usage: python -m cmconv [file]\n")
        return 2
    try:
        if args and args[0] != "-":
            with open(args[0], encoding="utf-8", newline="") as f:
                text = f.read()
        else:
            text = sys.stdin.buffer.read().decode("utf-8", "replace")
    except OSError as e:
        sys.stderr.write("cmconv: %s\n" % e)
        return 1
    sys.stdout.buffer.write(to_html(text).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
