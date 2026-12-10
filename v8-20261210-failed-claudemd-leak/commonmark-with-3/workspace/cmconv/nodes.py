"""Tree node used for both blocks and inlines."""


class Node:
    """A node of the document tree (block or inline), doubly linked."""

    def __init__(self, type_, start_line=0):
        self.type = type_
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.open = True
        self.content = ""  # accumulated raw text (blocks) / literal text (inlines)
        self.literal = ""
        self.start_line = start_line
        self.last_line_blank = False
        self.last_line_checked = False
        # list data
        self.list_data = None
        self.tight = True
        # code block data
        self.is_fenced = False
        self.fence_char = ""
        self.fence_length = 0
        self.fence_offset = 0
        self.info = ""
        # html block
        self.html_block_type = 0
        # heading
        self.level = 0
        # link / image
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
        if sibling.next is None and self.parent is not None:
            self.parent.last_child = sibling

    def children(self):
        c = self.first_child
        while c is not None:
            nxt = c.next
            yield c
            c = nxt
