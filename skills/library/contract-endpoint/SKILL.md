# Endpoint from the API contract (contract-endpoint)

The engine writes the endpoint for every API id a story cites when the fields map onto the schema.

- One module per operation: `src/routes/api_<n>_<path>.py`, registered with `@route`, errors as `problem()`.
- Response fields: a column of the same name (camelCase -> snake_case), the primary key for `id`, or a parent's
  name through a foreign key (`homeTeam` -> `home_team_id` -> `tbl_team.name`).
- Lists: `limit` checked against the contract's min/max, cursor paging on the primary key (`after`), filters for
  query parameters that are columns, `q`/`search` over text columns.
- Fields that do not map are listed for the developer; fill them in the generated module (keep its shape).
- Tests: `tests/test_api_<n>_*.py` start the server on a temp database, create rows with `src/fixtures.py`, and
  check status codes, required fields and their types, paging, 404 and 401.
