# Database migrations

## What is a migration?

Your tables are described in Python (`database/models.py`). The real PostgreSQL database is a separate thing that
already holds data. When you change the Python (add a column, a table, an index), the database does **not** change
by itself, and you cannot just delete and recreate it because it holds real orders and dishes.

A **migration** is a small numbered script that changes the database from one version to the next, e.g.
"add column `spice_level` to `dishes`". Alembic (the tool used here) remembers which scripts have already run in a
table called `alembic_version`, and runs only the new ones. The result:

- every change to the database is written down, in order, in git
- your laptop, a test database and the Railway database all end up with exactly the same tables
- data is kept; only the change is applied
- a mistake can be undone with a `downgrade`

## What is in this project

```
database/
  alembic.ini                 Alembic settings
  migrations/
    env.py                    connects Alembic to your database and models
    script.py.mako            template for new migration files
    versions/
      94c1f26c69f2_initial_schema.py            creates every table
      0002_categories_and_starter_menu.py       no-op (starter data was removed)
      0003_performance_and_idempotency.py       search indexes, orders.payload_hash
  migrate.py                  upgrade_to_head(), the function main.py calls
```

Order: `94c1f26c69f2` -> `0002` (head = latest).

## When do migrations run?

Automatically. Every time `main.py` starts, it runs `upgrade_to_head()`:

- empty database -> all tables are created and the starter menu is added
- database already up to date -> nothing happens
- new migration file added -> only that one is applied

If two servers start at the same moment, a database lock makes them take turns, so the migration never runs twice.

You can also run it yourself from the `backend` folder:

```bash
alembic -c database/alembic.ini upgrade head      # apply everything new
alembic -c database/alembic.ini current           # which version is the database at?
alembic -c database/alembic.ini history           # list all versions
alembic -c database/alembic.ini downgrade -1      # undo the last migration
alembic -c database/alembic.ini check             # do the models and the database still match?
```

(`DATABASE_URL` is read from `backend/.env`.)

## How to change the database (the normal workflow)

1. Edit `database/models.py`, e.g. add `spice_level: Mapped[int] = mapped_column(Integer, default=0)` to `Dish`.
2. Generate the migration:
   ```bash
   alembic -c database/alembic.ini revision --autogenerate -m "add dish spice level"
   ```
3. **Open the new file in `migrations/versions/` and read it.** Autogenerate is a draft: check that it does what you
   meant (it cannot tell a rename from "drop + add", which would lose data).
4. A new `NOT NULL` column on a table that already has rows needs a default, e.g.
   `sa.Column('spice_level', sa.Integer(), nullable=False, server_default='0')`.
5. Apply it: restart the server, or run `alembic -c database/alembic.ini upgrade head`.
6. Commit the model change and the migration file together.

## Rules

- **Never edit a migration that has already run** on any real database. Add a new migration instead.
- Never change tables by hand in the database (pgAdmin, psql, Railway console). The next migration would not match.
- Never use `Base.metadata.create_all()` in the app; migrations own the schema.
- Take a backup (Railway: Postgres service -> Backups) before a migration that drops or changes a column.
- `downgrade` can destroy data (it drops what the migration added). Do not run it on production unless you mean to.

## Troubleshooting

| Message | Meaning / fix |
|---|---|
| `Can't locate revision identified by '...'` | The database has a version this code does not know. You are running older code than the database. Pull the latest code. |
| `Multiple head revisions are present` | Two migrations were created from the same parent. Merge them: `alembic -c database/alembic.ini merge heads -m "merge"`. |
| `relation "..." already exists` | The tables were created without Alembic (e.g. `create_all`). If they match the models, run `alembic -c database/alembic.ini stamp head` once to tell Alembic they are up to date. |
| `check` says changes are detected | `models.py` differs from the database. Generate a migration (step 2 above). |

## Tests

Tests rebuild the whole schema through these same migrations, so a broken migration fails the test suite.
They use a separate `TEST_DATABASE_URL` and never touch your real database.
