"""Document tree nodes (blocks and inlines) with iterative traversal."""

CONTAINERS = frozenset(
    ["document", "block_quote", "list", "item", "paragraph", "heading",
     "emph", "strong", "link", "image"]
)


class Node:
    """A tree node. ``type`` is a string such as ``paragraph`` or ``emph``."""

    def __init__(self, type, literal=""):
        self.type = type
        self.literal = literal
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.open = True
        self.string_content = ""
        self.last_line_blank = False
        self.start_line = 0
        # list / item data
        self.list_type = None
        self.bullet_char = None
        self.delimiter = None
        self.start = 1
        self.tight = True
        self.marker_offset = 0
        self.padding = 0
        # headings / code / html
        self.level = 0
        self.fenced = False
        self.fence_char = None
        self.fence_length = 0
        self.fence_offset = 0
        self.info = ""
        self.html_type = 0
        # links / images
        self.destination = ""
        self.title = ""

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child is not None:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = self.last_child = child

    def unlink(self):
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first_child = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last_child = self.prev
        self.parent = self.next = self.prev = None

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next is not None:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if sibling.next is None and self.parent is not None:
            self.parent.last_child = sibling


def walk(root):
    """Yield ``(node, entering)`` pairs depth-first without recursion."""
    cur, entering = root, True
    while True:
        yield cur, entering
        if entering:
            if cur.first_child is not None:
                cur = cur.first_child
                continue
            if cur.type in CONTAINERS:
                entering = False
                continue
        if cur is root:
            return
        if cur.next is not None:
            cur, entering = cur.next, True
        else:
            cur, entering = cur.parent, False
