# dbms-csgy-6083-final-project
Final project for the course of CSGY-6083-INET Principles of DBMS (Fall 2026 NYU)

## Running the backend

The backend is a Django + Django REST Framework app in `backend/`, managed with [uv](https://docs.astral.sh/uv/) and backed by MySQL 8.4 (run via Docker).

### One-time prerequisites (macOS)

```bash
brew install uv mysql-client pkg-config
export PKG_CONFIG_PATH="$(brew --prefix mysql-client)/lib/pkgconfig"   # needed to build mysqlclient
```

uv downloads Python 3.12 automatically (pinned in `backend/.python-version`).

### Start it

```bash
cp backend/.env.example backend/.env       # adjust secrets if you like
docker compose up -d                        # starts MySQL; wait until `docker compose ps` shows "healthy"
cd backend
uv sync                                     # creates .venv and installs dependencies
uv run python manage.py migrate
uv run python manage.py runserver
```

Check it: `curl localhost:8000/api/health/` → `{"status":"ok","database":"ok"}` (HTTP 503 with `"database":"unavailable"` if MySQL is unreachable).

Run tests: `uv run python manage.py test`
