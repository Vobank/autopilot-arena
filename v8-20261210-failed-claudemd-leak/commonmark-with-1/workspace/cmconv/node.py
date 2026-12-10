"""Tree node shared by the block parser, inline parser and renderer."""


class Node:
    """A node of the document tree (block or inline) in a doubly linked list."""

    def __init__(self, type_, literal=None):
        self.type = type_
        self.literal = literal
        self.parent = None
        self.prev = None
        self.next = None
        self.first_child = None
        self.last_child = None
        self.open = True
        self.lines = []
        self.content = ''
        self.last_line_blank = False
        self.start_line = 0
        self.last_line_checked = False
        # type specific data
        self.list_data = None
        self.tight = True
        self.level = 0
        self.fenced = False
        self.fence_char = ''
        self.fence_length = 0
        self.fence_offset = 0
        self.info = ''
        self.html_block_type = 0
        self.destination = ''
        self.title = None

    def unlink(self):
        """Remove this node from its parent and siblings."""
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first_child = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last_child = self.prev
        self.parent = self.prev = self.next = None

    def append_child(self, child):
        """Append ``child`` as the last child."""
        child.unlink()
        child.parent = self
        if self.last_child is not None:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = self.last_child = child

    def insert_after(self, sibling):
        """Insert ``sibling`` right after this node."""
        sibling.unlink()
        sibling.next = self.next
        if sibling.next is not None:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if sibling.next is None and self.parent is not None:
            self.parent.last_child = sibling

    def children(self):
        """Iterate over the children (safe against unlinking the current one)."""
        c = self.first_child
        while c is not None:
            nxt = c.next
            yield c
            c = nxt
