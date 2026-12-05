"""Command-line interface."""
import argparse
import sys

from .store import Store, StoreError


def build_parser():
    parser = argparse.ArgumentParser(prog="todo", description="A tiny todo list.")
    parser.add_argument("--file", required=True, metavar="PATH", help="JSON file holding the list")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="add an item")
    add.add_argument("text", nargs="+")
    sub.add_parser("list", help="list items")
    for name, helptext in (("done", "mark an item done"), ("rm", "remove an item")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("id", type=int)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)  # usage errors exit 2
    try:
        store = Store.load(args.file)
        if args.command == "add":
            item_id = store.add(" ".join(args.text))
            store.save()
            print(f"added {item_id}")
        elif args.command == "list":
            for item in sorted(store.items, key=lambda i: i["id"]):
                mark = "x" if item["done"] else " "
                print(f"{item['id']} [{mark}] {item['text']}")
        elif args.command == "done":
            store.done(args.id)
            store.save()
            print(f"done {args.id}")
        elif args.command == "rm":
            store.remove(args.id)
            store.save()
            print(f"removed {args.id}")
    except (StoreError, OSError) as exc:
        print(f"todo: error: {exc}", file=sys.stderr)
        return 1
    return 0
