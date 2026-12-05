"""JSON-file persistence for todo items."""
import json
import os
import tempfile


class StoreError(Exception):
    """Raised for unreadable data or unknown ids."""


class Store:
    """A list of items plus a never-decreasing id counter, kept in one JSON file."""

    def __init__(self, path):
        self.path = path
        self.next_id = 1
        self.items = []

    @classmethod
    def load(cls, path):
        store = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return store
        except (OSError, ValueError) as exc:  # ValueError covers JSON and Unicode errors
            raise StoreError(f"cannot read {path}: {exc}") from exc
        try:
            store.items = [
                {"id": int(i["id"]), "text": str(i["text"]), "done": bool(i["done"])}
                for i in data["items"]
            ]
            store.next_id = int(data["next_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise StoreError(f"{path} is not a valid todo file") from exc
        store.next_id = max([store.next_id] + [i["id"] + 1 for i in store.items])
        return store

    def save(self):
        """Write atomically so a crash never leaves a half-written file."""
        directory = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".todo-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"next_id": self.next_id, "items": self.items}, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def add(self, text):
        item = {"id": self.next_id, "text": text, "done": False}
        self.next_id += 1
        self.items.append(item)
        return item["id"]

    def _find(self, item_id):
        for item in self.items:
            if item["id"] == item_id:
                return item
        raise StoreError(f"no such item: {item_id}")

    def done(self, item_id):
        self._find(item_id)["done"] = True

    def remove(self, item_id):
        self.items.remove(self._find(item_id))
