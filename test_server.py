import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

import server


class LibraryServerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config = server.AppConfig()
        self.config.admin_username = "owner"
        self.config.admin_password = "a-very-long-test-password"
        self.config.db_path = Path(self.temp_dir.name) / "library.sqlite3"
        server.initialize_database(self.config)
        self.httpd = server.LibraryServer(("127.0.0.1", 0), self.config)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.connection = HTTPConnection("127.0.0.1", self.httpd.server_port)
        self.origin = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self):
        self.connection.close()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def request(self, method, path, payload=None, cookie=None):
        headers = {"Origin": self.origin}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload)
        if cookie:
            headers["Cookie"] = cookie
        self.connection.request(method, path, body=body, headers=headers)
        response = self.connection.getresponse()
        result = json.loads(response.read())
        return response.status, result, response.getheader("Set-Cookie")

    def get_catalog(self):
        status, result, _ = self.request("GET", "/api/catalog")
        self.assertEqual(status, 200)
        return result

    def admin_cookie(self):
        status, _, cookie = self.request(
            "POST", "/api/login",
            {"username": "owner", "password": "a-very-long-test-password"},
        )
        self.assertEqual(status, 200)
        return cookie.split(";", 1)[0]

    def test_borrow_hides_last_copy_and_return_restores_it(self):
        catalog = self.get_catalog()
        book = next(book for book in catalog["books"] if book["title"] == "To Kill a Mockingbird")
        status, loan, _ = self.request("POST", "/api/borrow", {"book_id": book["id"], "borrower": "Reader"})
        self.assertEqual(status, 201)
        catalog = self.get_catalog()
        self.assertNotIn(book["id"], [item["id"] for item in catalog["books"]])
        self.assertEqual(catalog["stats"]["borrowed"], 1)

        status, _, _ = self.request("POST", "/api/borrow", {"book_id": book["id"], "borrower": "Another reader"})
        self.assertEqual(status, 409)
        status, returned, _ = self.request("POST", "/api/return", {"return_token": loan["return_token"]})
        self.assertEqual(status, 200)
        self.assertEqual(returned["title"], "To Kill a Mockingbird")
        self.assertFalse(returned["already_returned"])
        status, repeated_return, _ = self.request("POST", "/api/return", {"return_token": loan["return_token"]})
        self.assertEqual(status, 200)
        self.assertTrue(repeated_return["already_returned"])
        catalog = self.get_catalog()
        self.assertIn(book["id"], [item["id"] for item in catalog["books"]])
        self.assertEqual(catalog["stats"]["borrowed"], 0)

    def test_inventory_operations_require_owner_and_respect_active_loans(self):
        catalog = self.get_catalog()
        book = next(book for book in catalog["books"] if book["title"] == "The Hobbit")
        status, _, _ = self.request("POST", "/api/admin/adjust", {"book_id": book["id"], "change": 1})
        self.assertEqual(status, 401)

        cookie = self.admin_cookie()
        status, _, _ = self.request("POST", "/api/admin/adjust", {"book_id": book["id"], "change": 1}, cookie)
        self.assertEqual(status, 200)
        status, _, _ = self.request("POST", "/api/admin/remove", {"book_id": book["id"]}, cookie)
        self.assertEqual(status, 200)

        status, added, _ = self.request(
            "POST", "/api/admin/add",
            {"title": "New Library Book", "author": "A. Writer", "copies": 2},
            cookie,
        )
        self.assertEqual(status, 201)
        all_books = self.request("GET", "/api/admin/data", cookie=cookie)[1]["books"]
        added_book = next(item for item in all_books if item["title"] == added["title"])
        status, loan, _ = self.request(
            "POST", "/api/borrow", {"book_id": added_book["id"], "borrower": "Reader"}
        )
        self.assertEqual(status, 201)
        status, _, _ = self.request("POST", "/api/admin/remove", {"book_id": added_book["id"]}, cookie)
        self.assertEqual(status, 409)
        status, _, _ = self.request(
            "POST", "/api/admin/checkin", {"loan_id": loan["id"]}, cookie
        )
        self.assertEqual(status, 200)
        status, _, _ = self.request("POST", "/api/admin/remove", {"book_id": added_book["id"]}, cookie)
        self.assertEqual(status, 200)
        with server.database(self.config) as connection:
            history = connection.execute(
                "SELECT title, active FROM loans WHERE id = ?", (loan["id"],)
            ).fetchone()
        self.assertEqual(history["title"], "New Library Book")
        self.assertEqual(history["active"], 0)

    def test_pages_are_served_and_admin_session_can_sign_out(self):
        for path in (
            "/",
            "/index.html",
            "/about",
            "/about.html",
            "/how-to-borrow",
            "/how-to-borrow.html",
            "/admin",
            "/admin.html",
            "/styles.css",
            "/app.js",
            "/admin.js",
        ):
            self.connection.request("GET", path)
            response = self.connection.getresponse()
            body = response.read()
            self.assertEqual(response.status, 200, path)
            self.assertGreater(len(body), 0, path)

        status, _, _ = self.request("GET", "/api/admin/data")
        self.assertEqual(status, 401)
        cookie = self.admin_cookie()
        status, data, _ = self.request("GET", "/api/admin/data", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(len(data["books"]), 6)
        status, _, _ = self.request("POST", "/api/logout", {}, cookie)
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/api/admin/data", cookie=cookie)
        self.assertEqual(status, 401)

    def test_empty_catalog_stays_empty_after_database_reinitialization(self):
        cookie = self.admin_cookie()
        books = self.request("GET", "/api/admin/data", cookie=cookie)[1]["books"]
        for book in books:
            status, _, _ = self.request(
                "POST", "/api/admin/remove", {"book_id": book["id"]}, cookie
            )
            self.assertEqual(status, 200)

        server.initialize_database(self.config)
        catalog = self.get_catalog()
        self.assertEqual(catalog["books"], [])
        self.assertEqual(catalog["stats"]["titles"], 0)


if __name__ == "__main__":
    unittest.main()
