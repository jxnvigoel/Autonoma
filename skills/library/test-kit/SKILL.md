# API test harness (test-kit)

Subclass `tests.apptest.AppTestCase`. `self.call("GET", "/api/v1/x", token=self.token())` returns (status, body). `self.make("tbl_x")` inserts a valid row (parents included). Name the AC in each test (`# AC-001`).
