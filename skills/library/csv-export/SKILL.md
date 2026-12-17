# CSV export (csv-export)

`GET /api/v1/export/<table>.csv` (admin). Columns named like password/hash/token/secret are left out; cells starting with = + - @ get a leading apostrophe.
