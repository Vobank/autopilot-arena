"""Command-line interface for the todo app."""
import argparse
import sys

from .store import StoreError, Store


def build_parser():
    parser = argparse.ArgumentParser(prog="todo", description="A tiny todo app.")
    parser.add_argument("--file", required=True, help="path of the todo file")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="add an item")
    add.add_argument("text", nargs="+")
    sub.add_parser("list", help="list items")
    for name, help_ in (("done", "mark an item done"), ("rm", "remove an item")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("id", type=int)
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        store = Store(args.file)
        if args.command == "add":
            print(f"added {store.add(' '.join(args.text))}")
        elif args.command == "list":
            for item in store.items():
                mark = "x" if item["done"] else " "
                print(f"{item['id']} [{mark}] {item['text']}")
        elif args.command == "done":
            store.done(args.id)
            print(f"done {args.id}")
        elif args.command == "rm":
            store.remove(args.id)
            print(f"removed {args.id}")
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
