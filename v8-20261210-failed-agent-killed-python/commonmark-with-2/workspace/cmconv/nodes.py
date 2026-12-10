"""AST node used by the block and inline parsers and the HTML renderer."""

CONTAINERS = frozenset(
    ["document", "block_quote", "list", "item", "paragraph", "heading",
     "emph", "strong", "link", "image"])


class Node:
    """A node of the document tree (doubly linked sibling list)."""

    __slots__ = (
        "type", "parent", "first_child", "last_child", "prev", "next",
        "open", "string_content", "literal", "info", "level", "destination",
        "title", "list_data", "is_fenced", "fence_char", "fence_length",
        "fence_offset", "html_block_type", "last_line_blank", "tight",
        "start_line")

    def __init__(self, type_):
        self.type = type_
        self.parent = self.first_child = self.last_child = None
        self.prev = self.next = None
        self.open = True
        self.string_content = ""
        self.literal = None
        self.info = None
        self.level = 0
        self.destination = None
        self.title = None
        self.list_data = None
        self.is_fenced = False
        self.fence_char = None
        self.fence_length = 0
        self.fence_offset = 0
        self.html_block_type = 0
        self.last_line_blank = False
        self.tight = True
        self.start_line = 0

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

    def walk(self):
        """Yield (node, entering) pairs for the subtree rooted here."""
        node, entering = self, True
        while node is not None:
            yield node, entering
            if entering and node.type in CONTAINERS:
                if node.first_child is not None:
                    node = node.first_child
                else:
                    entering = False
            elif node is self:
                break
            elif node.next is not None:
                node = node.next
                entering = True
            else:
                node = node.parent
                entering = False
