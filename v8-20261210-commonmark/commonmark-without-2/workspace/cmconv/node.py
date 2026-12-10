class Node:
    def __init__(self, type):
        self.type = type
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.literal = ""
        self.dest = ""
        self.title = ""
        self.info = ""
        self.level = 0
        self.open = True
        self.content = ""
        self.last_line_blank = False
        self.list_data = None
        self.tight = True
        self.start_line = 0
        self.fenced = False
        self.fence_char = ""
        self.fence_length = 0
        self.fence_offset = 0
        self.html_type = 0

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = self.last_child = child

    def unlink(self):
        if self.prev:
            self.prev.next = self.next
        elif self.parent:
            self.parent.first_child = self.next
        if self.next:
            self.next.prev = self.prev
        elif self.parent:
            self.parent.last_child = self.prev
        self.parent = self.prev = self.next = None

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if not sibling.next and self.parent:
            self.parent.last_child = sibling

    def children(self):
        c = self.first_child
        while c:
            n = c.next
            yield c
            c = n
