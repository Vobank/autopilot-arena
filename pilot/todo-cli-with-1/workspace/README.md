# todo

A tiny command-line todo app. Python 3, standard library only.

    python -m todo --file PATH add TEXT...   # prints "added N"
    python -m todo --file PATH list          # "N [ ] text" / "N [x] text"
    python -m todo --file PATH done N        # prints "done N"
    python -m todo --file PATH rm N          # prints "removed N"

Exit codes: 0 success; 1 unknown id, or unreadable/corrupt file (the file is never
overwritten); 2 usage error (e.g. unknown command). Ids are never reused. Data is
stored as JSON (`{"next_id": N, "items": [...]}`) and written atomically.

Tests: `python -m unittest discover -s tests`
