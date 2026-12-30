# KeepMoney

A self-hosted price tracker for Turkish online stores. Paste a product link and KeepMoney keeps its price history, tells you whether today's price is actually good, and alerts you when a product hits its target or when a whole set of products (for example the parts of a PC build) fits your budget.

It has a web dashboard, a Telegram bot and a command-line tool, all backed by the same Python service layer. Built with FastAPI, SQLAlchemy, React and TypeScript.

**Status:** personal project that runs locally or with Docker Compose. It is not offered as a hosted service. The interface, code comments and detailed docs are in Turkish; this page is the English overview.

![Dashboard listing six tracked products with their price signal, distance to target and a 90-day trend line](docs/images/dashboard.png)

![Product page with a price verdict, 90-day low, median and the price history chart](docs/images/product.png)

*The Turkish interface with sample products and prices.*

## Features

- **Price context:** 90-day low and median, all-time low, trend, and a plain-language verdict for each product.
- **Fake-discount check:** flags a price that is lower than it was in the last 14 days but still more than 10% above its 90-day median.
- **Set budgets:** group products and get an alert when their combined price fits the budget, even if no single item has hit its own target.
- **Several stores per product:** the cheapest source wins. The app can search the Akakçe price-comparison site for candidates; you pick the right match. Where the comparison page lists them, the number of sellers and the second-cheapest price are shown too.
- **Alerts:** target price, percentage drop, new 30-day low, fake discount, set budget, unreadable source, and, for items you mark as bought, a drop below what you paid within 14 days. Night-time Telegram messages wait until morning.
- **Dashboard:** price history chart with target and 90-day low lines (optionally split by store), filtering and sorting, set comparison and a deals page. Items can be paused or muted, and an extra cost such as shipping can be added to targets and set budgets.
- **Suspicious prices are re-read:** a value that looks wrong must be confirmed by a second reading before it enters the history.
- **Your data:** CSV export of the list and price history, JSON export of the account, and account deletion.

A verdict needs at least 5 days of readings; percentage-drop, new-low and fake-discount alerts need 7.

## How it works

```
web dashboard ─ FastAPI ┐
Telegram bot ───────────┼─ service layer ─ SQLite / PostgreSQL
command line ───────────┘        │
                          background worker ─ store pages
```

The worker picks the products that are due and, for each source:

1. checks the store's `robots.txt` and waits its turn for that host;
2. fetches the page with `requests` and Playwright, in the order the site rule sets, falling back from one to the other;
3. looks for the price in order of trust: JSON-LD, site selector, meta tags, then a text pattern;
4. validates the result, stores the reading, creates alerts and schedules the next check (normally 30 minutes to 24 hours later).

If a page is recognised as a bot wall, the worker stops there and leaves that source alone for a while.

Design points worth a look:

- **Pure domain layer** (`analiz.py`, `karar.py`, `fiyat.py`, `zaman.py`): no database, network or framework imports. `tests/test_katmanlar.py` enforces this by parsing imports.
- **SSRF protection** (`aglar.py`, `cekici.py`): users supply URLs, so every resolved IP must be public and each redirect hop is checked again, both in `requests` and inside Playwright.
- **No double reads:** a product is claimed with a single conditional `UPDATE` and a time-limited lease, which works the same way on SQLite and PostgreSQL. Per-host rate limits are kept per process, so run only one worker.
- **Decision records:** 84 design decisions with their reasons in [`docs/MIMARI.md`](docs/MIMARI.md).

## Getting started

You need Python 3.12+ and Node.js 22+.

### Windows and macOS

| Step | Windows | macOS |
|---|---|---|
| Install everything and verify | `kur.bat` | `kur.command` |
| Start the API, the worker, and the bot if a token is set | `basla.bat` | `basla.command` |
| Stop | `dur.bat` | `dur.command` |

### Manual setup (Linux/macOS)

```bash
git clone https://github.com/menesdeniz1/keepmoney && cd keepmoney
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install playwright && playwright install chromium   # required by the main store rules
cp .env.example .env
mkdir -p data && alembic upgrade head
```

Then run each of these in its own terminal, with the virtual environment active:

```bash
uvicorn keepmoney.api.app:app --reload      # API on http://localhost:8000
python -m keepmoney.zamanlayici             # worker: this is what reads prices
cd arayuz && npm ci && npm run dev          # dashboard on http://localhost:5173
python -m keepmoney.bot                     # optional: Telegram bot
```

Open http://localhost:5173, register and paste a product link. The first price appears after the worker has read the page. In this local setup the API documentation is at http://localhost:8000/docs.

### Docker Compose

Requires Docker Compose 2.24+.

```bash
cp .env.example .env
docker compose up -d
```

The stack runs PostgreSQL, migrations, the API, Caddy (TLS), the worker and the bot. Set these in `.env` first:

| Variable | Value |
|---|---|
| `POSTGRES_PAROLA` | database password |
| `KEEPMONEY_JWT_GIZLI_ANAHTAR` | output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `KEEPMONEY_ALAN_ADI` | your domain, or `localhost` for a local trial |
| `KEEPMONEY_SITE_ADRESI`, `KEEPMONEY_CORS_KAYNAKLARI` | the public address, e.g. `https://your-domain` (`https://localhost` for a local trial) |
| `KEEPMONEY_TELEGRAM_BOT_TOKEN`, `KEEPMONEY_TELEGRAM_BOT_ADI` | optional; always set your own bot's token and username together |
| `KEEPMONEY_SMTP_*` | optional; password-reset email needs it |

Application settings are listed in [`.env.example`](.env.example), and the full guide, including backups and monitoring, is in [`docs/CALISTIRMA.md`](docs/CALISTIRMA.md). Automatic daily backups cover SQLite only; with Docker, back up PostgreSQL yourself as described there.

## Command line

```bash
python -m keepmoney.cli ekle <url> --hedef 45000    # track a product with a target price
python -m keepmoney.cli liste                       # tracked products, prices and signals
python -m keepmoney.cli detay 12                    # sources and price analysis
python -m keepmoney.cli set-olustur "Desk" --butce 60000 --izleme 12 13
python -m keepmoney.cli tara --izleme 12            # read this product now
python -m keepmoney.cli --help                      # all commands
```

Register an account in the dashboard first; if there is more than one, pass `--eposta <address>` or set `KEEPMONEY_CLI_EPOSTA`. Every command accepts `--json`. This is a local admin tool: it does not ask for a password, so anyone with access to the database can use it.

## Supported sites

There are rule files for 13 sites in [`keepmoney/siteler/`](keepmoney/siteler): 11 stores plus the comparison sites Akakçe and Cimri. Links from other shops are tried with a generic extractor.

- Whether a price can be read depends on the store's current HTML and bot protection. The rules for İncehesap, İtopya, MediaMarkt, Cimri and Tebilon have not yet been checked against a real page.
- To test links yourself, run `python betikler/kaynak_dene.py <url>`. Results of earlier runs are in [`docs/DEVIR.md`](docs/DEVIR.md).
- Stores may restrict automated access in their terms of use; check them before you track a site.

## Development

```bash
pytest -q && ruff check .                                  # backend
cd arayuz && npm run lint && npm test && npm run build     # frontend
```

[GitHub Actions](.github/workflows/ci.yml) runs backend tests on Linux and Windows, Playwright and end-to-end browser tests, and frontend lint, type check, tests and build on every pull request. Pushes to `main` add PostgreSQL migrations up and down, the Docker image and the full Compose stack. Tests use saved pages and a fake fetcher, so they do not show whether a store still serves the same HTML.

| Path | Contents |
|---|---|
| `keepmoney/` | domain logic, services, worker, API (`api/`), bot (`bot/`), CLI |
| `arayuz/` | React 19, TypeScript, Vite, TanStack Query, Recharts, Tailwind CSS 4 |
| `migrations/` | Alembic migrations |
| `betikler/` | setup, backup, restore, link testing and load testing scripts |
| `docs/` | architecture decisions, operations guide, roadmap and handover notes (Turkish) |

## Authorship

Built by Mücahid Enes Deniz by directing AI coding agents (Claude Code). He set the requirements and design decisions and merged the work through pull requests; most commits carry a `Co-Authored-By: Claude` trailer.

KeepMoney grew out of `tracker`, a single-user Telegram price bot, and an earlier web prototype.

## Türkçe

KeepMoney, Türkiye'deki mağazalar için kişisel bir fiyat ve bütçe takip uygulamasıdır. Windows'ta `kur.bat`, ardından `basla.bat` yeterlidir. Kurulum ve canlıya alma: [`docs/CALISTIRMA.md`](docs/CALISTIRMA.md). Projenin durumu ve bilinen tuzaklar: [`docs/DEVIR.md`](docs/DEVIR.md).

## Security and license

Report vulnerabilities privately as described in [`SECURITY.md`](SECURITY.md). Released under the [MIT License](LICENSE).
