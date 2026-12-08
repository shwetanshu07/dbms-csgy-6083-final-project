# CARE Cruise Line — Part 2 development specification

CS-GY 6083 · Principles of Database Systems · Fall 2026 · Three-person group project

This is the finalized design baseline and interactive prototype for a Django/MySQL cruise booking and employee management system. The two supplied SQL files establish the initial database foundation; the Django backend, actual MySQL setup and verification, remaining database routines and final submission report are not yet implemented.


## Documentation

| File | Purpose |
|---|---|
| `docs/01_PROJECT_SPECIFICATION.md` | Business rules, scope, assumptions, rubric |
| `docs/02_DATABASE_DESIGN.md` | Original schema, changes, constraints, migration |
| `docs/03_FEATURES_AND_WORKFLOWS.md` | Pages, roles, workflows and validations |
| `docs/04_DATABASE_OPERATIONS.md` | SQL reports, routines, locks, indexes |
| `docs/05_TECHNICAL_GUIDELINES.md` | Technical architecture, security, conventions |
| `docs/06_IMPLEMENTATION_ROADMAP.md` | Implementation phases and checklists |


1. Initialize the Django project and configure the MySQL connection.
2. Create the custom GSC_USER model.
3. Run Django migrations to create the user and framework tables.
4. Execute 01_schema.sql.
5. Create the demo accounts, employee groups and permissions through Django.
6. Execute 02_seed_data.sql.
7. Verify that the tables, constraints and data are correct.
8. Update the implementation roadmap checklist.
The updated Markdown files already specify this setup order.

Sample prompts
- Implement task CUS-01 from the implementation roadmap. Follow AGENTS.md and all referenced specification sections.

- Implement Phase 3 of the implementation roadmap. Complete the tasks in dependency order and update the checklist as each task is verified.

- Review the implementation roadmap, inspect the existing codebase and identify the next incomplete task that is ready for development.