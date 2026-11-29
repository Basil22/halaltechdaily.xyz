# Admin Roles System

## Overview

Role-based access control (RBAC) for the admin panel. Replaces the single shared credential with a proper user management system.

## Roles

| Role | Access Level | Use Case |
|------|-------------|----------|
| **Admin** | Full access — all routes + user management | Owner (Basil). Can create/delete other admin accounts. |
| **Moderator** | Sources, flags, community approvals, subscriber preference editing | Trusted helper who curates content and can view/edit subscriber preferences. Emails are masked for moderators; only admins see full addresses. Cannot manage admin accounts. |
| **Viewer** | Dashboard view only | Observer who checks stats. No write actions anywhere. |

## Route Permissions

| Route | Minimum Role |
|-------|--------------|
| `/admin` (dashboard) | Viewer |
| `/admin/preferences` | Moderator |
| `/admin/subscribers/<id>` | Moderator |
| `/admin/subscribers/<id>/preferences` | Moderator |
| `/admin/subscribers/<id>/reset-preferences` | Moderator |
| `/admin/sources` | Moderator |
| `/admin/sources/toggle` | Moderator |
| `/admin/community-sources` | Moderator |
| `/admin/community-sources/add` | Moderator |
| `/admin/community-sources/review` | Moderator |
| `/admin/flags` | Moderator |
| `/admin/flags/review` | Moderator |
| `/admin/users` | Admin |
| `/admin/users/add` | Admin |
| `/admin/users/<id>/delete` | Admin |

## Technical Details

- **Password hashing:** bcrypt with 12 rounds
- **Auth:** HTTP Basic Auth (stateless, no cookies)
- **Database:** `admin_users` table in SQLite
- **Migration:** On first request, if `admin_users` table is empty, auto-creates Admin from env vars `ADMIN_USER`/`ADMIN_PASS`
- **Self-protection:** Admin cannot delete their own account

## Files

- `admin_auth.py` — Auth helpers (`require_role()`, `hash_password()`, `verify_password()`)
- `db.py` — `admin_users` table + CRUD functions
- `app.py` — Route decorators + `/admin/users*` management routes
- `templates/admin_users.html` — Admin user management page
- `templates/admin_preferences.html` — Aggregate preference insights
- `templates/admin_subscriber.html` — Per-subscriber preference editor (admin/moderator)

## Setup

1. `pip install bcrypt`
2. Run the app once — the `admin_users` table is created automatically
3. On first admin login, the env-var credentials are auto-seeded as an Admin account
4. From `/admin/users`, create additional accounts with desired roles
