"""JSON-file persistence for todo items."""
import json
import os


class StoreError(Exception):
    """A user-facing storage or lookup error."""


class Store:
    """Items kept in a JSON file; ids are never reused."""

    def __init__(self, path):
        self.path = path
        self._data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {"next_id": 1, "items": []}
        except (ValueError, OSError) as exc:
            raise StoreError(f"cannot read {self.path}: {exc}") from exc
        if not (isinstance(data, dict) and isinstance(data.get("items"), list)
                and isinstance(data.get("next_id"), int)):
            raise StoreError(f"{self.path}: unexpected file contents")
        return data

    def _save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as exc:
            raise StoreError(f"cannot write {self.path}: {exc}") from exc

    def _find(self, item_id):
        for item in self._data["items"]:
            if item["id"] == item_id:
                return item
        raise StoreError(f"no item with id {item_id}")

    def items(self):
        return sorted(self._data["items"], key=lambda i: i["id"])

    def add(self, text):
        item_id = self._data["next_id"]
        self._data["next_id"] = item_id + 1
        self._data["items"].append({"id": item_id, "text": text, "done": False})
        self._save()
        return item_id

    def done(self, item_id):
        self._find(item_id)["done"] = True
        self._save()

    def remove(self, item_id):
        self._data["items"].remove(self._find(item_id))
        self._save()
