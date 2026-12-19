# Rasoi Express backend

One FastAPI server that serves both the customer app and the admin panel, on one PostgreSQL database.

```
backend/
├── main.py          starts the server: runs migrations, creates the first owner, mounts all routers
├── admin/           admin panel API
│   ├── routers/     auth, catalog (categories + dishes), orders, dashboard, settings
│   ├── services/    order status rules, audit log, dish photo storage (Cloudinary)
│   ├── schemas.py   request / response shapes
│   ├── security.py  password hashing, JWT login, role checks
│   └── tests/
├── user_app/        customer app API
│   ├── routers/     menu, orders (place + track)
│   ├── services/    order creation (prices are always taken from the database)
│   ├── schemas.py
│   └── tests/
├── database/        everything database-related and nothing else
│   ├── base.py, session.py   the engine / sessions (one for the whole app)
│   ├── models.py             all tables
│   ├── maintenance.py        daily retention job (archive old orders, purge old logs)
│   ├── migrations/, alembic.ini, migrate.py
│   └── MIGRATIONS.md         what migrations are and how to use them
└── share/           used by both admin and user_app
    ├── config.py    all settings (reads backend/.env)
    ├── ratelimit.py, status.py (order statuses), content.py (site text read from the database), cache.py, phone.py, media.py
```

`user_app` uses an underscore because Python cannot import a folder named `user-app`.

## Run

```bash
pip install -r requirements.txt
cp .env.example .env        # fill in JWT_SECRET and BOOTSTRAP_PASSWORD (12+ chars)
uvicorn main:app --reload
```

On start the server applies database migrations and, if there are no admin accounts, creates the owner from
`BOOTSTRAP_USERNAME` / `BOOTSTRAP_PASSWORD` (remove the password from `.env` afterwards).
API docs (development only): http://localhost:8000/docs

Nothing is hard-coded: there is no starter menu or site text. After the first login, fill in **Website** (brand, contact,
order options, payment methods) and **Menu** in the admin panel. Ordering needs at least one order option and one
payment method.

## Tests

```bash
pip install -r requirements-dev.txt
pytest   # defaults to postgresql://postgres:postgres@localhost:5432/rasoi_test
```

Tests delete and rebuild every table, so they only run against a database whose name contains `test`.
`.env` now points at the same `rasoi_test` database, so running pytest erases whatever is in it.

## Production checklist

- `ENVIRONMENT=production`, a long random `JWT_SECRET`, explicit `CORS_ORIGINS` (no `*`)
- all three `CLOUDINARY_*` values (local disk is not used in production)
- `BEHIND_PROXY=true` on Railway or any host with a proxy in front, so rate limits count each customer separately

- run migrations as a release step: `python -m database.migrate` (they are skipped on start when `ENVIRONMENT=production`)
- put the API and database in the same region on private networking; add `?sslmode=require` to a remote `DATABASE_URL`
- set `PROXY_HOPS` (or `CLIENT_IP_HEADER=CF-Connecting-IP` behind Cloudflare) so rate limits see real client addresses
- `/docs` is off in production; security headers and HSTS are on
