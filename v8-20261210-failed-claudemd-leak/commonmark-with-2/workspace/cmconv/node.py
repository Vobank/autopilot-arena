"""Tree node shared by the block parser, the inline parser and the renderer."""


class Node:
    """A node of the document tree (block or inline)."""

    def __init__(self, type, literal=None):
        self.type = type
        self.literal = literal
        self.parent = None
        self.first = None
        self.last = None
        self.prev = None
        self.next = None
        self.open = True
        self.content = ''
        self.last_line_blank = False
        self.last_line_checked = False
        self.start_line = 0
        # type specific data
        self.level = 0
        self.info = ''
        self.destination = ''
        self.title = ''
        self.is_fenced = False
        self.fence_char = ''
        self.fence_length = 0
        self.fence_offset = 0
        self.html_type = 0
        self.list_data = None

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last is not None:
            self.last.next = child
            child.prev = self.last
            self.last = child
        else:
            self.first = self.last = child

    def unlink(self):
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last = self.prev
        self.parent = self.prev = self.next = None

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next is not None:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if sibling.next is None and self.parent is not None:
            self.parent.last = sibling

    def children(self):
        c = self.first
        while c is not None:
            nxt = c.next
            yield c
            c = nxt
