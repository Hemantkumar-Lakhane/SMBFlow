# Database

PostgreSQL ORM models, SQL migrations, and catalog seeders.

## Structure

- `models/`: SQLAlchemy async models (`core.py` for organizations, users, runs, approvals, reports, QA, and billing).
- `migrations/`: Ordered SQL migration scripts.
- `seed/`: Idempotent seeders for billing plans, workflow catalog entitlements, and scope definitions.
