# 🤝 Contributing to Antigravity Telegram Bridge

Thank you for your interest in improving the **Antigravity Telegram Remote Approval Bridge**! We welcome contributions from the community.

---

## 🛠️ Development Setup

1. **Fork and Clone the Repository:**
   ```bash
   git clone https://github.com/ericstandlee/antigravity-telegram-bridge.git
   cd antigravity-telegram-bridge
   ```

2. **Create a Virtual Environment:**
   ```bash
   python -m venv .venv
   
   # Windows:
   .venv\Scripts\activate
   # macOS / Linux:
   source .venv/bin/activate
   ```

3. **Install Dependencies in Editable Mode with Dev Tools:**
   ```bash
   pip install -e ".[dev]"
   ```

4. **Set Up Environment Variables:**
   ```bash
   # Windows:
   copy .env.example .env
   # macOS / Linux:
   cp .env.example .env
   ```
   Fill in your test bot token and personal chat ID in `.env`.

---

## 🧪 Running the Test Suite

We maintain 100% passing tests with extensive mock coverage across all CDP sockets, risk scoring engines, and Telegram interactions.

Run the test suite:
```bash
pytest -v
```

Run test suite with coverage:
```bash
pytest --cov=src -v
```

---

## 📐 Coding Standards

- **Code Formatting**: Follow PEP 8 style standards.
- **Async Safety**: Ensure all CDP WebSocket operations and Telegram handlers are non-blocking and catch socket disconnects cleanly.
- **Secret Redaction**: If adding new tool call or command parsers, ensure all raw parameters pass through `self.redactor.sanitize()`.
- **HTML Escaping**: Any dynamic user strings sent to Telegram must be sanitized with `html.escape()` and bounded by `safe_truncate_html()`.

---

## 🚀 Pull Request Workflow

1. Create a descriptive feature branch:
   ```bash
   git checkout -b feature/my-awesome-enhancement
   ```
2. Commit your changes following [Conventional Commits](https://www.conventionalcommits.org/):
   - `feat: add support for custom notification sound`
   - `fix: resolve label text truncation on small mobile screens`
   - `docs: update quickstart instructions for macOS`
3. Ensure all tests pass (`pytest -v`).
4. Push your branch and open a Pull Request against the `main` branch.
