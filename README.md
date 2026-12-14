# CARE Cruise Line

CS-GY 6083 · Principles of Database Systems · Fall 2026

## Project overview

CARE is a web application for a cruise line where customers can look through upcoming cruises, book rooms for their travel group, add packages such as dining or Wi-Fi, and pay their bill all at once or in parts. Staff use the same site to plan trips, track payments and manage the business.

CARE helps the business in several ways. Customers can serve themselves, browsing, booking and paying on their own without staff handling each step. The system also prevents costly mistakes, because a room can't be sold twice and a group can't be overcharged or charged twice. Finally, it gives clear analytics, such as booking history, repeat travelers and which packages sell together, so the business can make better decisions.

Built with Django 5.2 (Python 3.12) and MySQL 8.4.

## Setup and running the project

Run every command from the repository root, in a terminal on macOS/Linux (or Git Bash / WSL on Windows).

### 1. Install the prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/), started and running. MySQL runs in a container.
- [uv](https://docs.astral.sh/uv/), which installs Python 3.12 and the project's packages.
- On macOS, the MySQL client library that the `mysqlclient` package compiles against:

  ```bash
  brew install uv mysql-client pkg-config
  export PKG_CONFIG_PATH="/opt/homebrew/opt/mysql-client/lib/pkgconfig"   # also add this line to ~/.zshrc
  ```

### 2. Get the code and install the packages

```bash
git clone https://github.com/shwetanshu07/dbms-csgy-6083-final-project.git
cd dbms-csgy-6083-final-project
cd backend && uv sync && cd ..
```

You don't need to activate a virtual environment. The `make` commands run everything through `uv`.

### 3. Create the settings file

```bash
cp backend/.env.example backend/.env
```

The example values work as they are on your own machine. If port 3306 is already in use (for example, by a local MySQL), set `DB_PORT=3307` in `backend/.env`.

### 4. Start MySQL

```bash
make db-up
```

The first time, this creates the MySQL container and its two accounts: `care_migrator`, which builds the database, and `care_app`, which the website connects as.

### 5. Build and fill the database

```bash
make reset-db
```

This deletes and rebuilds the `cruise` database. In order, it:

1. creates the tables, views and stored procedures;
2. gives the website account its permissions;
3. creates the demo accounts;
4. loads the seed data (`Seed loaded: 219 SQL-managed rows, all counts match.`);
5. loads the sample cruises, customers, bookings and payments (`Sample data loaded.`).

Run it again at any time to go back to a fresh database.

### 6. Start the website

```bash
make run
```

Open **http://localhost:8000**. Stop the site with Ctrl+C.

To see the site as visitors do, use `make demo` instead of `make run`. It shows the site's own error pages, not Django's debug pages.

### 7. Sign in

| Username | Role |
|---|---|
| `maya` | Customer |
| `admin` | Administrator |
| `ops` | Operations Manager |
| `finance` | Finance Employee |

All four use the password `CareDemo!2026` (`DEMO_ACCOUNT_PASSWORD` in `backend/.env`), and so do the sample customers and staff. You can sign in with the username or the email. Emails, such as account confirmation and password reset, are printed in the terminal that is running the site.

### Every day after that

```bash
make db-up    # start MySQL (after a restart, or after Docker Desktop was closed)
make run      # start the website
```

Your data is kept between runs. To check the code and run the test suite on MySQL, use `make check` and `make test`.

### Alternative: Docker only

To run the site without installing uv or Python, start everything in Docker:

```bash
cp backend/.env.example backend/.env
docker compose up --build
```

On an empty database, this builds it and loads the demo accounts, seed and sample data, then starts the site on http://localhost:8000. Use `docker compose down` to stop it. `docker compose down -v` also deletes the database.

## Documentation

| File | Purpose |
|---|---|
| [docs/01_PROJECT_SPECIFICATION.md](docs/01_PROJECT_SPECIFICATION.md) | Business rules, scope, assumptions, rubric |
| [docs/02_DATABASE_DESIGN.md](docs/02_DATABASE_DESIGN.md) | Original schema, changes, constraints, migration |
| [docs/03_FEATURES_AND_WORKFLOWS.md](docs/03_FEATURES_AND_WORKFLOWS.md) | Pages, roles, workflows and validations |
| [docs/04_DATABASE_OPERATIONS.md](docs/04_DATABASE_OPERATIONS.md) | SQL reports, routines, locks, indexes |
| [docs/05_TECHNICAL_GUIDELINES.md](docs/05_TECHNICAL_GUIDELINES.md) | Technical architecture, security, conventions |
| [docs/06_IMPLEMENTATION_ROADMAP.md](docs/06_IMPLEMENTATION_ROADMAP.md) | Implementation phases and checklists |
| [docs/07_UI_STYLE_GUIDE.md](docs/07_UI_STYLE_GUIDE.md) | Layouts, guards, menus, colors, type and CSS classes for every page |
