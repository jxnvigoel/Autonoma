# Schema-aware test data (fixtures-kit)

Use `from src import fixtures` then `fixtures.make(conn, "<table>", col=value)` in tests instead of writing INSERTs
by hand. Parent rows for NOT NULL foreign keys are created for you, CHECK (IN / BETWEEN / >=) constraints are
respected and text primary keys get a random id. The returned dict is the inserted row.
