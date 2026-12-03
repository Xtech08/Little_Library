#!/usr/bin/env python3
"""Network-accessible Little Library app using only Python's standard library."""

from __future__ import annotations

import hmac
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parent
COOKIE_NAME = "little_library_session"
SESSION_SECONDS = 12 * 60 * 60
SEED_BOOKS = (
    ("Pride and Prejudice", "Jane Austen", 3),
    ("The Hobbit", "J. R. R. Tolkien", 2),
    ("The Little Prince", "Antoine de Saint-Exupéry", 2),
    ("To Kill a Mockingbird", "Harper Lee", 1),
    ("Jane Eyre", "Charlotte Brontë", 2),
    ("The Alchemist", "Paulo Coelho", 3),
)


class AppConfig:
    def __init__(self) -> None:
        self.admin_username = os.environ.get("LIBRARY_ADMIN_USERNAME", "librarian")
        self.admin_password = os.environ.get("LIBRARY_ADMIN_PASSWORD", "")
        self.db_path = Path(os.environ.get("LIBRARY_DB_PATH", ROOT / "library.sqlite3")).expanduser()
        self.port = int(os.environ.get("LIBRARY_PORT", "8000"))
        self.failed_logins: dict[str, list[float]] = {}
        self.login_lock = threading.Lock()


def connect(config: AppConfig) -> sqlite3.Connection:
    connection = sqlite3.connect(config.db_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def database(config: AppConfig) -> Iterator[sqlite3.Connection]:
    connection = connect(config)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(config: AppConfig) -> None:
    config.db_path.parent.mkdir(parents=True, exist_ok=True)
    with database(config) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS books (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL COLLATE NOCASE UNIQUE,
                author TEXT NOT NULL DEFAULT '',
                total INTEGER NOT NULL CHECK (total >= 0),
                available INTEGER NOT NULL CHECK (available >= 0 AND available <= total)
            );
            CREATE TABLE IF NOT EXISTS loans (
                id TEXT PRIMARY KEY,
                book_id TEXT NOT NULL,
                title TEXT NOT NULL,
                borrower TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                borrowed_at TEXT NOT NULL,
                returned_at TEXT
            );
            CREATE INDEX IF NOT EXISTS loans_active_book ON loans(book_id, active);
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        seeded = connection.execute(
            "SELECT 1 FROM app_meta WHERE key = 'starter_catalog_seeded'"
        ).fetchone()
        if seeded is None:
            connection.executemany(
                "INSERT INTO books (id, title, author, total, available) VALUES (?, ?, ?, ?, ?)",
                [
                    (secrets.token_urlsafe(12), title, author, copies, copies)
                    for title, author, copies in SEED_BOOKS
                ],
            )
            connection.execute(
                "INSERT INTO app_meta (key, value) VALUES ('starter_catalog_seeded', 'true')"
            )


class LibraryHandler(BaseHTTPRequestHandler):
    server_version = "LittleLibrary"
    sys_version = ""

    @property
    def config(self) -> AppConfig:
        return self.server.config  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _headers(self, content_type: str, length: int, cache: str = "no-store") -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; font-src 'self'; script-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")

    def send_json(self, status: int, value: object, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._headers("application/json; charset=utf-8", len(body))
        if extra_headers:
            for name, content in extra_headers.items():
                self.send_header(name, content)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status: int, message: str) -> None:
        self.send_json(status, {"error": message})

    def read_json(self) -> dict[str, object]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid request length.") from exc
        if length < 1 or length > 16_384:
            raise ValueError("Request body must be between 1 byte and 16 KB.")
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Request must use JSON.")
        try:
            value = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Request body must be valid JSON.") from exc
        if not isinstance(value, dict):
            raise ValueError("Request body must be a JSON object.")
        return value

    def require_same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None or urlsplit(origin).netloc != self.headers.get("Host"):
            self.send_error_json(HTTPStatus.FORBIDDEN, "Request origin was not accepted.")
            return False
        return True

    def session_token(self) -> str | None:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        morsel = cookie.get(COOKIE_NAME)
        return morsel.value if morsel else None

    def is_admin(self) -> bool:
        token = self.session_token()
        if not token:
            return False
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        now = int(time.time())
        with database(self.config) as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            result = connection.execute(
                "SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at >= ?",
                (token_hash, now),
            ).fetchone()
        return result is not None

    def require_admin(self) -> bool:
        if self.is_admin():
            return True
        self.send_error_json(HTTPStatus.UNAUTHORIZED, "Sign in required.")
        return False

    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        if path == "/api/catalog":
            self.get_catalog()
            return
        if path == "/api/admin/me":
            authenticated = self.is_admin()
            self.send_json(HTTPStatus.OK, {"authenticated": authenticated})
            return
        if path == "/api/admin/data":
            if self.require_admin():
                self.get_admin_data()
            return
        routes = {
            "/": "index.html",
            "/index.html": "index.html",
            "/about": "about.html",
            "/about.html": "about.html",
            "/how-to-borrow": "how-to-borrow.html",
            "/how-to-borrow.html": "how-to-borrow.html",
            "/admin": "admin.html",
            "/admin.html": "admin.html",
            "/styles.css": "styles.css",
            "/app.js": "app.js",
            "/admin.js": "admin.js",
        }
        filename = routes.get(path)
        if filename is None:
            self.send_error_json(HTTPStatus.NOT_FOUND, "Page not found.")
            return
        file_path = ROOT / filename
        content_type = "text/css; charset=utf-8" if filename.endswith(".css") else (
            "text/javascript; charset=utf-8" if filename.endswith(".js") else "text/html; charset=utf-8"
        )
        try:
            body = file_path.read_bytes()
        except OSError:
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "Page could not be loaded.")
            return
        self.send_response(HTTPStatus.OK)
        self._headers(content_type, len(body), "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def get_catalog(self) -> None:
        with database(self.config) as connection:
            books = connection.execute(
                "SELECT id, title, author, total, available FROM books WHERE available > 0 ORDER BY title COLLATE NOCASE"
            ).fetchall()
            stats = connection.execute(
                """
                SELECT COUNT(*) AS titles,
                       COALESCE(SUM(available), 0) AS available,
                       COALESCE(SUM(total - available), 0) AS borrowed
                FROM books
                """
            ).fetchone()
        self.send_json(HTTPStatus.OK, {
            "books": [dict(row) for row in books],
            "stats": dict(stats),
        })

    def get_admin_data(self) -> None:
        with database(self.config) as connection:
            books = connection.execute(
                "SELECT id, title, author, total, available FROM books ORDER BY title COLLATE NOCASE"
            ).fetchall()
            loans = connection.execute(
                """
                SELECT id, borrower, borrowed_at, title
                FROM loans WHERE active = 1 ORDER BY borrowed_at
                """
            ).fetchall()
        self.send_json(HTTPStatus.OK, {
            "books": [dict(row) for row in books],
            "loans": [dict(row) for row in loans],
        })

    def do_POST(self) -> None:
        if not self.require_same_origin():
            return
        path = urlsplit(self.path).path
        try:
            payload = self.read_json()
        except ValueError as exc:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return

        routes = {
            "/api/login": self.login,
            "/api/logout": self.logout,
            "/api/borrow": self.borrow,
            "/api/return": self.return_book,
            "/api/admin/add": self.add_book,
            "/api/admin/adjust": self.adjust_book,
            "/api/admin/remove": self.remove_book,
            "/api/admin/checkin": self.check_in,
        }
        action = routes.get(path)
        if action is None:
            self.send_error_json(HTTPStatus.NOT_FOUND, "Action not found.")
            return
        action(payload)

    def login(self, payload: dict[str, object]) -> None:
        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            self.send_error_json(HTTPStatus.BAD_REQUEST, "Enter your username and password.")
            return
        now = time.time()
        address = self.client_address[0]
        with self.config.login_lock:
            recent = [stamp for stamp in self.config.failed_logins.get(address, []) if now - stamp < 900]
            self.config.failed_logins[address] = recent
            if len(recent) >= 5:
                self.send_error_json(HTTPStatus.TOO_MANY_REQUESTS, "Too many sign-in attempts. Try again in 15 minutes.")
                return
        valid = (
            hmac.compare_digest(username, self.config.admin_username)
            and hmac.compare_digest(password, self.config.admin_password)
        )
        if not valid:
            with self.config.login_lock:
                self.config.failed_logins.setdefault(address, []).append(now)
            self.send_error_json(HTTPStatus.UNAUTHORIZED, "Username or password is incorrect.")
            return

        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        expires = int(now) + SESSION_SECONDS
        with database(self.config) as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at < ?", (int(now),))
            connection.execute("INSERT INTO sessions (token_hash, expires_at) VALUES (?, ?)", (token_hash, expires))
        with self.config.login_lock:
            self.config.failed_logins.pop(address, None)
        cookie = f"{COOKIE_NAME}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_SECONDS}"
        self.send_json(HTTPStatus.OK, {"authenticated": True}, {"Set-Cookie": cookie})

    def logout(self, _payload: dict[str, object]) -> None:
        token = self.session_token()
        headers = {"Set-Cookie": f"{COOKIE_NAME}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"}
        if token:
            token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
            with database(self.config) as connection:
                connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
        self.send_json(HTTPStatus.OK, {"authenticated": False}, headers)

    @staticmethod
    def text(payload: dict[str, object], key: str, label: str, maximum: int) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
            raise ValueError(f"{label} is required and must be at most {maximum} characters.")
        return value.strip()

    @staticmethod
    def integer(payload: dict[str, object], key: str, label: str, minimum: int, maximum: int) -> int:
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum or value > maximum:
            raise ValueError(f"{label} must be a whole number between {minimum} and {maximum}.")
        return value

    def borrow(self, payload: dict[str, object]) -> None:
        try:
            book_id = self.text(payload, "book_id", "Book", 100)
            borrower = self.text(payload, "borrower", "Name", 80)
        except ValueError as exc:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        loan_id = secrets.token_urlsafe(12)
        try:
            with database(self.config) as connection:
                connection.execute("BEGIN IMMEDIATE")
                changed = connection.execute(
                    "UPDATE books SET available = available - 1 WHERE id = ? AND available > 0",
                    (book_id,),
                ).rowcount
                if changed == 0:
                    self.send_error_json(HTTPStatus.CONFLICT, "That book is no longer available.")
                    return
                book = connection.execute("SELECT title FROM books WHERE id = ?", (book_id,)).fetchone()
                connection.execute(
                    """INSERT INTO loans (id, book_id, title, borrower, token_hash, borrowed_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        loan_id,
                        book_id,
                        book["title"],
                        borrower,
                        token_hash,
                        datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    ),
                )
                title = book["title"]
        except sqlite3.Error:
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "The borrow could not be recorded.")
            return
        self.send_json(HTTPStatus.CREATED, {"id": loan_id, "title": title, "return_token": token})

    def return_book(self, payload: dict[str, object]) -> None:
        try:
            token = self.text(payload, "return_token", "Return details", 200)
        except ValueError as exc:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
        with database(self.config) as connection:
            connection.execute("BEGIN IMMEDIATE")
            loan = connection.execute(
                """SELECT id, book_id, active, title
                   FROM loans WHERE token_hash = ?""",
                (token_hash,),
            ).fetchone()
            if loan is None:
                self.send_error_json(HTTPStatus.NOT_FOUND, "No active borrow record was found for this return.")
                return
            if not loan["active"]:
                self.send_json(HTTPStatus.OK, {"title": loan["title"], "already_returned": True})
                return
            connection.execute(
                "UPDATE loans SET active = 0, returned_at = ? WHERE id = ?",
                (datetime.now(timezone.utc).strftime("%Y-%m-%d"), loan["id"]),
            )
            connection.execute("UPDATE books SET available = available + 1 WHERE id = ?", (loan["book_id"],))
        self.send_json(HTTPStatus.OK, {"title": loan["title"], "already_returned": False})

    def add_book(self, payload: dict[str, object]) -> None:
        if not self.require_admin():
            return
        try:
            title = self.text(payload, "title", "Title", 100)
            author_value = payload.get("author", "")
            if not isinstance(author_value, str) or len(author_value.strip()) > 80:
                raise ValueError("Author must be at most 80 characters.")
            author = author_value.strip()
            copies = self.integer(payload, "copies", "Copies", 1, 999)
        except ValueError as exc:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        try:
            with database(self.config) as connection:
                connection.execute(
                    "INSERT INTO books (id, title, author, total, available) VALUES (?, ?, ?, ?, ?)",
                    (secrets.token_urlsafe(12), title, author, copies, copies),
                )
        except sqlite3.IntegrityError:
            self.send_error_json(HTTPStatus.CONFLICT, "That title is already in the library. Use “Add copy” instead.")
            return
        self.send_json(HTTPStatus.CREATED, {"title": title})

    def adjust_book(self, payload: dict[str, object]) -> None:
        if not self.require_admin():
            return
        book_id = payload.get("book_id")
        change = payload.get("change")
        if (
            not isinstance(book_id, str)
            or not book_id
            or isinstance(change, bool)
            or not isinstance(change, int)
            or change not in (-1, 1)
        ):
            self.send_error_json(HTTPStatus.BAD_REQUEST, "Choose one copy to add or remove.")
            return
        with database(self.config) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if change == 1:
                changed = connection.execute(
                    "UPDATE books SET total = total + 1, available = available + 1 WHERE id = ? AND total < 999",
                    (book_id,),
                ).rowcount
            else:
                changed = connection.execute(
                    "UPDATE books SET total = total - 1, available = available - 1 WHERE id = ? AND available > 0",
                    (book_id,),
                ).rowcount
        if changed == 0:
            self.send_error_json(HTTPStatus.CONFLICT, "No available copy can be removed, or the title no longer exists.")
            return
        self.send_json(HTTPStatus.OK, {"updated": True})

    def remove_book(self, payload: dict[str, object]) -> None:
        if not self.require_admin():
            return
        book_id = payload.get("book_id")
        if not isinstance(book_id, str) or not book_id:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "Choose a title to remove.")
            return
        with database(self.config) as connection:
            connection.execute("BEGIN IMMEDIATE")
            changed = connection.execute(
                "DELETE FROM books WHERE id = ? AND total = available",
                (book_id,),
            ).rowcount
        if changed == 0:
            self.send_error_json(HTTPStatus.CONFLICT, "The title has an active borrow or no longer exists. Check in its copies first.")
            return
        self.send_json(HTTPStatus.OK, {"removed": True})

    def check_in(self, payload: dict[str, object]) -> None:
        if not self.require_admin():
            return
        loan_id = payload.get("loan_id")
        if not isinstance(loan_id, str) or not loan_id:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "Choose a borrowed book to check in.")
            return
        with database(self.config) as connection:
            connection.execute("BEGIN IMMEDIATE")
            loan = connection.execute(
                "SELECT id, book_id FROM loans WHERE id = ? AND active = 1",
                (loan_id,),
            ).fetchone()
            if loan is None:
                self.send_error_json(HTTPStatus.CONFLICT, "That book has already been checked in.")
                return
            connection.execute(
                "UPDATE loans SET active = 0, returned_at = ? WHERE id = ?",
                (datetime.now(timezone.utc).strftime("%Y-%m-%d"), loan_id),
            )
            connection.execute("UPDATE books SET available = available + 1 WHERE id = ?", (loan["book_id"],))
        self.send_json(HTTPStatus.OK, {"checked_in": True})


class LibraryServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], config: AppConfig) -> None:
        super().__init__(address, LibraryHandler)
        self.config = config


def main() -> None:
    config = AppConfig()
    if len(config.admin_password) < 12:
        raise SystemExit("Set LIBRARY_ADMIN_PASSWORD to a unique password with at least 12 characters.")
    if config.port < 1 or config.port > 65535:
        raise SystemExit("LIBRARY_PORT must be between 1 and 65535.")
    initialize_database(config)
    server = LibraryServer(("0.0.0.0", config.port), config)
    print(f"Little Library is running on port {config.port}.")
    print("Open http://localhost:%d here, or use this computer's LAN IP on a trusted local network." % config.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Little Library.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
