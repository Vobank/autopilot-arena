"""Document tree node shared by the block parser, inline parser and renderer."""


class Node:
    """A node of the document tree (doubly linked sibling list)."""

    __slots__ = (
        "type", "parent", "first_child", "last_child", "prev", "next",
        "open", "literal", "content", "level", "info", "fence_char",
        "fence_len", "fence_offset", "list_data", "html_type", "tight",
        "last_line_blank", "checked", "start_line", "destination", "title",
        "is_fenced",
    )

    def __init__(self, type_, start_line=0):
        self.type = type_
        self.parent = self.first_child = self.last_child = None
        self.prev = self.next = None
        self.open = True
        self.literal = ""
        self.content = ""
        self.level = 0
        self.info = ""
        self.fence_char = ""
        self.fence_len = 0
        self.fence_offset = 0
        self.list_data = None
        self.html_type = 0
        self.tight = True
        self.last_line_blank = False
        self.checked = False
        self.start_line = start_line
        self.destination = ""
        self.title = ""
        self.is_fenced = False

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child is not None:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = self.last_child = child

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.prev = self
        sibling.parent = self.parent
        if self.next is not None:
            self.next.prev = sibling
            sibling.next = self.next
        else:
            self.parent.last_child = sibling
        self.next = sibling

    def unlink(self):
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first_child = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last_child = self.prev
        self.parent = self.prev = self.next = None

    def children(self):
        c = self.first_child
        while c is not None:
            nxt = c.next
            yield c
            c = nxt
