# Little Library

A small, network-accessible library catalog with shared inventory, public borrowing and returns, and an owner-only collection dashboard. The server uses Python's standard library and SQLite; no packages need to be installed.

## Start the library server

Python 3.10 or later is required. On a Mac, double-click `start-library.command` in this folder. It asks you to create a librarian password (at least 12 characters), then starts the server. Keep the Terminal window open while the library is in use.

Alternatively, start it from Terminal:

```sh
export LIBRARY_ADMIN_PASSWORD='choose-a-long-unique-password'
export LIBRARY_ADMIN_USERNAME='librarian'
python3 server.py
```

The server listens on port `8000`. On the library computer, open `http://localhost:8000`. On another device connected to the same trusted Wi-Fi/LAN, open `http://<library-computer-ip>:8000` (for example, `http://192.168.1.25:8000`). Find the library computer's local IP in its network settings. Allow Python through the computer's firewall for the private network if prompted.

Open `http://localhost:8000/admin` and sign in with username `librarian` and the password entered when starting the server. Use **Add a book** to add titles, **+ Add copy** or **− Remove copy** to change counts, and **Remove title** to delete a title when none of its copies are borrowed. If a borrowed book comes back, check it in from the dashboard; then its copy can also be removed or its title deleted.

Keep the server running while the website is in use. Do not forward port 8000 from your router or expose this HTTP server to the public internet: this setup is intended for a trusted local network and does not encrypt traffic. For public access, use an HTTPS-enabled hosted deployment instead.

## Use the site

- **Browse books** shows only titles with an available copy. Borrowing asks for a name, updates shared availability, and saves return details in that browser.
- **Your borrowed books** lets a reader return books from the same browser. The librarian can check in any physical return from the dashboard, including one borrowed from another device.
- **Librarian** is password protected. From there, the owner can add a title, add or remove individual copies, remove titles that are not currently borrowed, and check in books.
- The **How it works** and **About** pages explain the collection and borrowing flow.

The database is saved in `library.sqlite3` beside the server and is created on first start. Keep a backup of this file; it contains the collection and loan records. Removing a title does not erase its completed loan records. The initial catalog is seeded only when the database has no titles.

Use the running server URL (`http://localhost:8000`) for catalog data, borrowing, and librarian sign-in. The HTML pages can also be opened directly to read their content, but direct file mode does not connect to the shared catalog or owner tools.

## Configuration

- `LIBRARY_ADMIN_PASSWORD` (required): owner password; use a unique password with at least 12 characters.
- `LIBRARY_ADMIN_USERNAME` (optional): owner login name; defaults to `librarian`.
- `LIBRARY_DB_PATH` (optional): path for the SQLite database; defaults to `library.sqlite3` in this folder.
- `LIBRARY_PORT` (optional): server port; defaults to `8000`.
