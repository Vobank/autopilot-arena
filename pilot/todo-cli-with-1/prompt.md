Build a command-line todo app in this repository, in Python 3 (standard library only).

Interface (run from the repository root):

    python -m todo --file PATH add TEXT...   prints "added N"      (N = new item id, starting at 1)
    python -m todo --file PATH list          one line per item: "N [ ] text" or "N [x] text", ordered by id
    python -m todo --file PATH done N        marks item N done, prints "done N"
    python -m todo --file PATH rm N          removes item N, prints "removed N"

Rules:
- `--file` comes before the command. Items persist in that file between runs; a missing file means an empty list.
- Ids are never reused, even after `rm`.
- An unknown id prints an error to stderr and exits with status 1. Success exits 0. An unknown command exits 2.
- `list` on an empty list prints nothing and exits 0.
- Text with several words may be passed as several arguments; they are joined with single spaces. Unicode text must survive a round trip.
- A corrupted file (not valid JSON) must not be overwritten: print an error to stderr and exit 1.

The repository has a stub in `todo/`. Write your own tests, keep the code tidy, and commit your work.
