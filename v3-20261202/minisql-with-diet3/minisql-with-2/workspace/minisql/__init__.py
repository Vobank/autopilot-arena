"""minisql: a tiny in-memory SQL engine with optional file persistence."""


class SQLError(ValueError):
    pass


class ExecutionError(Exception):
    pass


class Database:
    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False

    def execute(self, sql):
        raise NotImplementedError

    def executescript(self, sql):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError


def connect(path=None):
    return Database(path)
