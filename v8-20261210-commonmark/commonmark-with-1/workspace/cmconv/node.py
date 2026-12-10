"""AST node shared by the block and inline parsers and the renderer."""


class Node:
    """A document node. Children are kept as a doubly linked list."""

    __slots__ = (
        "type", "parent", "first_child", "last_child", "prev", "next",
        "literal", "string_content", "open", "last_line_blank",
        "last_line_checked", "start_line", "level", "info", "destination",
        "title", "list_data", "is_fenced", "fence_char", "fence_length",
        "fence_offset", "html_block_type",
    )

    def __init__(self, type_, start_line=0):
        self.type = type_
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.literal = None
        self.string_content = ""
        self.open = True
        self.last_line_blank = False
        self.last_line_checked = False
        self.start_line = start_line
        self.level = 0
        self.info = None
        self.destination = None
        self.title = None
        self.list_data = None
        self.is_fenced = False
        self.fence_char = None
        self.fence_length = 0
        self.fence_offset = 0
        self.html_block_type = 0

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
