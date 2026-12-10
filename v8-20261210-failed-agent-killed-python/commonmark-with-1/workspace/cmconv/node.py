"""Document tree node shared by the block parser, inline parser and renderer."""


class Node:
    """A node in a doubly linked tree (blocks and inlines)."""

    def __init__(self, type_):
        self.type = type_
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.literal = ""
        self.string_content = ""
        self.lines = []
        self.open = True
        self.start_line = 0
        self.last_line_blank = False
        self.last_line_checked = False
        # list data
        self.list_data = None
        self.tight = True
        # headings
        self.level = 0
        # code blocks
        self.is_fenced = False
        self.fence_char = ""
        self.fence_length = 0
        self.fence_offset = 0
        self.info = ""
        # html blocks
        self.html_block_type = 0
        # links / images
        self.destination = ""
        self.title = None

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child is not None:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = child
            self.last_child = child

    def unlink(self):
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first_child = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last_child = self.prev
        self.parent = None
        self.next = None
        self.prev = None

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next is not None:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if sibling.next is None and sibling.parent is not None:
            sibling.parent.last_child = sibling


CONTAINERS = frozenset(
    ["document", "block_quote", "list", "item", "paragraph", "heading",
     "emph", "strong", "link", "image"]
)


def walk(root):
    """Yield (node, entering) events in document order."""
    node = root
    entering = True
    while True:
        yield node, entering
        if entering and node.first_child is not None:
            node = node.first_child
            continue
        if entering and node.type in CONTAINERS:
            yield node, False
        if node is root:
            break
        if node.next is not None:
            node = node.next
            entering = True
        else:
            node = node.parent
            entering = False
