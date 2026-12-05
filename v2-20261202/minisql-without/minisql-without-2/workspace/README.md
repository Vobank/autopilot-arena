# minisql

Tiny in-memory SQL engine with optional file persistence (Python 3, standard library only).

    import minisql
    db = minisql.connect()            # or minisql.connect("file.db")
    db.execute("create table t (a integer)")

Modules: `lexer`, `parser`, `evaluator` (expression compiler), `query` (SELECT), `engine`
(`Database`, DDL/DML/transactions), `storage` (file format). Run tests with
`python -m unittest discover -s tests`.
