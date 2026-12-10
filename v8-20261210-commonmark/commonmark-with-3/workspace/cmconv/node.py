"""Shared tree node used for both block and inline elements."""


class Node:
    """A node of the document tree (blocks and inlines share this class)."""

    def __init__(self, type_):
        self.type = type_
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.literal = ""
        self.string_content = ""
        self.open = True
        self.last_line_blank = False
        self.last_line_checked = False
        self.start_line = 0
        # lists / items
        self.list_data = None
        self.tight = True
        # code blocks
        self.is_fenced = False
        self.fence_char = ""
        self.fence_length = 0
        self.fence_offset = 0
        self.info = ""
        # html blocks
        self.html_block_type = 0
        # headings
        self.level = 0
        # links
        self.destination = ""
        self.title = ""

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = child
            self.last_child = child

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if not sibling.next:
            sibling.parent.last_child = sibling

    def unlink(self):
        if self.prev:
            self.prev.next = self.next
        elif self.parent:
            self.parent.first_child = self.next
        if self.next:
            self.next.prev = self.prev
        elif self.parent:
            self.parent.last_child = self.prev
        self.parent = None
        self.next = None
        self.prev = None

    def children(self):
        c = self.first_child
        while c:
            nxt = c.next
            yield c
            c = nxt
