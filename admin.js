(() => {
  const loginPanel = document.querySelector("#login-panel");
  const dashboard = document.querySelector("#dashboard");
  const serverNotice = document.querySelector("#server-notice");
  const loginForm = document.querySelector("#login-form");
  const loginError = document.querySelector("#login-error");
  const addError = document.querySelector("#add-error");
  const bookList = document.querySelector("#admin-books");
  const loanList = document.querySelector("#admin-loans");
  const toast = document.querySelector("#toast");
  let toastTimer;

  function notify(message) {
    toast.textContent = message;
    toast.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("visible"), 2800);
  }

  async function api(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) }
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Something went wrong. Please try again.");
    return data;
  }

  function showLogin() {
    serverNotice.hidden = true;
    loginPanel.hidden = false;
    dashboard.hidden = true;
  }

  function showOffline() {
    serverNotice.hidden = false;
    loginPanel.hidden = true;
    dashboard.hidden = true;
  }

  function showDashboard() {
    serverNotice.hidden = true;
    loginPanel.hidden = true;
    dashboard.hidden = false;
    loadDashboard();
  }

  function renderBooks(books) {
    bookList.replaceChildren();
    if (books.length === 0) {
      const empty = document.createElement("p");
      empty.className = "section-subtitle";
      empty.textContent = "No titles in the collection yet.";
      bookList.append(empty);
      return;
    }
    books.forEach((book) => {
      const row = document.createElement("div");
      row.className = "admin-row";
      const name = document.createElement("div");
      const title = document.createElement("p");
      title.className = "admin-book-title";
      title.textContent = book.title;
      const author = document.createElement("p");
      author.className = "admin-book-meta";
      author.textContent = book.author || "Author not listed";
      name.append(title, author);
      const stock = document.createElement("span");
      stock.className = "admin-available";
      stock.textContent = `${book.available} / ${book.total} available`;
      const actions = document.createElement("div");
      actions.className = "admin-actions";
      const plus = document.createElement("button");
      plus.type = "button";
      plus.textContent = "+ Add copy";
      plus.addEventListener("click", () => adjust(book.id, 1));
      const minus = document.createElement("button");
      minus.type = "button";
      minus.textContent = "− Remove copy";
      minus.disabled = book.available === 0;
      minus.addEventListener("click", () => adjust(book.id, -1));
      actions.append(plus, minus);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "danger";
      remove.textContent = "Remove title";
      remove.disabled = book.available !== book.total;
      remove.addEventListener("click", () => removeBook(book));
      row.append(name, stock, actions, remove);
      bookList.append(row);
    });
  }

  function renderLoans(loans) {
    loanList.replaceChildren();
    if (loans.length === 0) {
      const empty = document.createElement("p");
      empty.className = "section-subtitle";
      empty.textContent = "No books are currently borrowed.";
      loanList.append(empty);
      return;
    }
    loans.forEach((loan) => {
      const row = document.createElement("div");
      row.className = "loan-admin-row";
      const details = document.createElement("div");
      details.textContent = loan.title;
      const borrower = document.createElement("span");
      borrower.textContent = `${loan.borrower} · ${loan.borrowed_at}`;
      const checkin = document.createElement("button");
      checkin.type = "button";
      checkin.className = "button-return";
      checkin.textContent = "Check in";
      checkin.setAttribute("aria-label", `Check in ${loan.title} borrowed by ${loan.borrower}`);
      checkin.addEventListener("click", () => checkIn(loan));
      row.append(details, borrower, checkin);
      loanList.append(row);
    });
  }

  async function loadDashboard() {
    try {
      const data = await api("/api/admin/data");
      renderBooks(data.books);
      renderLoans(data.loans);
    } catch (error) {
      if (error.message === "Sign in required.") showLogin();
      else notify(error.message);
    }
  }

  async function adjust(bookId, change) {
    try {
      await api("/api/admin/adjust", { method: "POST", body: JSON.stringify({ book_id: bookId, change }) });
      await loadDashboard();
      notify(change > 0 ? "Copy added to the collection." : "Copy removed from the collection.");
    } catch (error) { notify(error.message); }
  }

  async function removeBook(book) {
    if (!window.confirm(`Remove “${book.title}” from the library?`)) return;
    try {
      await api("/api/admin/remove", { method: "POST", body: JSON.stringify({ book_id: book.id }) });
      await loadDashboard();
      notify("Title removed from the library.");
    } catch (error) { notify(error.message); }
  }

  async function checkIn(loan) {
    if (!window.confirm(`Check in “${loan.title}” returned by ${loan.borrower}?`)) return;
    try {
      await api("/api/admin/checkin", { method: "POST", body: JSON.stringify({ loan_id: loan.id }) });
      await loadDashboard();
      notify("Book checked in and availability updated.");
    } catch (error) { notify(error.message); }
  }

  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    loginError.hidden = true;
    const values = new FormData(loginForm);
    try {
      await api("/api/login", {
        method: "POST",
        body: JSON.stringify({ username: values.get("username"), password: values.get("password") })
      });
      loginForm.reset();
      showDashboard();
    } catch (error) {
      loginError.textContent = error.message;
      loginError.hidden = false;
    }
  });

  document.querySelector("#add-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    addError.hidden = true;
    const values = new FormData(event.currentTarget);
    try {
      await api("/api/admin/add", {
        method: "POST",
        body: JSON.stringify({
          title: values.get("title"),
          author: values.get("author"),
          copies: Number(values.get("copies"))
        })
      });
      event.currentTarget.reset();
      event.currentTarget.elements.copies.value = "1";
      await loadDashboard();
      notify("New title added to the library.");
    } catch (error) {
      addError.textContent = error.message;
      addError.hidden = false;
    }
  });

  document.querySelector("#logout").addEventListener("click", async () => {
    try { await api("/api/logout", { method: "POST", body: "{}" }); }
    catch (error) { console.error("Sign out failed.", error); }
    showLogin();
  });

  api("/api/admin/me")
    .then((data) => data.authenticated ? showDashboard() : showLogin())
    .catch(showOffline);
  window.setInterval(() => {
    if (!dashboard.hidden) loadDashboard();
  }, 15_000);
})();
