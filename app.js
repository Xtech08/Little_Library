(() => {
  const TOKEN_KEY = "little-library-return-tokens-v1";
  const booksEl = document.querySelector("#book-list");
  if (!booksEl) return;

  const loansEl = document.querySelector("#loan-list");
  const search = document.querySelector("#search");
  const toast = document.querySelector("#toast");
  const borrowDialog = document.querySelector("#borrow-dialog");
  const borrowForm = document.querySelector("#borrow-form");
  const borrowerName = document.querySelector("#borrower-name");
  const borrowDialogBook = document.querySelector("#borrow-dialog-book");
  let books = [];
  let selectedBook = null;
  let toastTimer;

  function getTokens() {
    try {
      const saved = JSON.parse(localStorage.getItem(TOKEN_KEY) || "[]");
      return Array.isArray(saved) ? saved : [];
    } catch (error) {
      console.error("Could not read saved borrow records.", error);
      return [];
    }
  }

  function saveTokens(tokens) {
    try {
      localStorage.setItem(TOKEN_KEY, JSON.stringify(tokens));
    } catch (error) {
      console.error("Could not save your borrow record.", error);
      notify("Your borrow was recorded, but this browser could not save the return details.");
    }
  }

  function notify(message) {
    toast.textContent = message;
    toast.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("visible"), 2800);
  }

  function emptyState(title, message) {
    const box = document.createElement("div");
    box.className = "empty-state";
    const heading = document.createElement("strong");
    heading.textContent = title;
    const text = document.createElement("span");
    text.textContent = message;
    box.append(heading, text);
    return box;
  }

  function renderBooks() {
    const query = search.value.trim().toLocaleLowerCase();
    const visible = books.filter((book) =>
      `${book.title} ${book.author}`.toLocaleLowerCase().includes(query)
    );
    booksEl.replaceChildren();

    if (visible.length === 0) {
      const allOut = books.length === 0;
      booksEl.append(emptyState(
        allOut ? "The shelves are taking a little rest" : "No books match that search",
        allOut ? "Please check back soon for available books." : "Try searching for a different title or author."
      ));
      return;
    }

    visible.forEach((book, index) => {
      const card = document.createElement("article");
      card.className = "book-card";
      const top = document.createElement("div");
      top.className = "book-topline";
      const left = document.createElement("div");
      const category = document.createElement("span");
      category.className = "book-category";
      category.textContent = index % 2 === 0 ? "A shelf favorite" : "For your next chapter";
      const title = document.createElement("h3");
      title.className = "book-title";
      title.textContent = book.title;
      const author = document.createElement("p");
      author.className = "book-author";
      author.textContent = book.author || "Author not listed";
      left.append(category, title, author);
      const icon = document.createElement("span");
      icon.className = "book-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = book.title.trim().charAt(0).toLocaleUpperCase();
      top.append(left, icon);

      const footer = document.createElement("div");
      footer.className = "book-footer";
      const availability = document.createElement("span");
      availability.className = "availability";
      availability.textContent = `${book.available} ${book.available === 1 ? "copy" : "copies"} ready`;
      const borrow = document.createElement("button");
      borrow.className = "button-small";
      borrow.type = "button";
      borrow.textContent = "Borrow";
      borrow.setAttribute("aria-label", `Borrow ${book.title}`);
      borrow.addEventListener("click", () => openBorrowDialog(book));
      footer.append(availability, borrow);
      card.append(top, footer);
      booksEl.append(card);
    });
  }

  function renderLoans() {
    loansEl.replaceChildren();
    const tokens = getTokens();
    if (tokens.length === 0) {
      loansEl.append(emptyState("Your next read is out there", "Borrow a book and it will appear here."));
      return;
    }
    tokens.forEach((loan, index) => {
      const card = document.createElement("article");
      card.className = "loan-card";
      const details = document.createElement("div");
      const title = document.createElement("p");
      title.className = "loan-title";
      title.textContent = loan.title;
      const borrower = document.createElement("p");
      borrower.className = "loan-detail";
      borrower.textContent = `Borrowed by ${loan.borrower}`;
      details.append(title, borrower);
      const button = document.createElement("button");
      button.className = "button-return";
      button.type = "button";
      button.textContent = "Return";
      button.setAttribute("aria-label", `Return ${loan.title}`);
      button.addEventListener("click", () => returnBook(loan, index));
      card.append(details, button);
      loansEl.append(card);
    });
  }

  async function request(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) }
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Something went wrong. Please try again.");
    return payload;
  }

  async function refresh() {
    try {
      const data = await request("/api/catalog");
      books = data.books;
      document.querySelector("#title-count").textContent = data.stats.titles;
      document.querySelector("#available-count").textContent = data.stats.available;
      document.querySelector("#borrowed-count").textContent = data.stats.borrowed;
      renderBooks();
    } catch (error) {
      console.error("Could not load the library catalog.", error);
      booksEl.replaceChildren(emptyState("The library is unavailable right now", "Please refresh the page in a moment."));
    }
  }

  function openBorrowDialog(book) {
    selectedBook = book;
    borrowDialogBook.textContent = book.title;
    borrowerName.value = "";
    borrowDialog.showModal();
    borrowerName.focus();
  }

  async function borrowBook(book, borrower) {
    try {
      const loan = await request("/api/borrow", {
        method: "POST",
        body: JSON.stringify({ book_id: book.id, borrower })
      });
      saveTokens([...getTokens(), { token: loan.return_token, title: loan.title, borrower }]);
      notify(`“${loan.title}” is yours for now. Keep it safe!`);
      renderLoans();
      await refresh();
    } catch (error) {
      notify(error.message);
      await refresh();
    }
  }

  borrowForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const borrower = borrowerName.value.trim();
    if (!selectedBook || !borrower) return;
    const book = selectedBook;
    selectedBook = null;
    borrowDialog.close();
    borrowBook(book, borrower);
  });

  document.querySelector("#cancel-borrow").addEventListener("click", () => borrowDialog.close());

  async function returnBook(loan, index) {
    try {
      const result = await request("/api/return", {
        method: "POST",
        body: JSON.stringify({ return_token: loan.token })
      });
      const tokens = getTokens();
      tokens.splice(index, 1);
      saveTokens(tokens);
      notify(result.already_returned
        ? `“${result.title}” was already checked in. Your record is cleared.`
        : `“${result.title}” is back on the shelf. Thank you!`);
      renderLoans();
      await refresh();
    } catch (error) {
      notify(error.message);
    }
  }

  search.addEventListener("input", renderBooks);
  renderLoans();
  refresh();
  window.setInterval(refresh, 15_000);
})();
