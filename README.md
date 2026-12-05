# Google Calendar Two-Way Sync API

A FastAPI backend that keeps **PostgreSQL** and **Google Calendar** in
synchronisation, in both directions, including recurring events.

- Events created/updated/deleted through the REST API are written to the
  database **and** pushed to Google Calendar.
- Events created/updated/deleted directly in Google Calendar are pulled back
  into the database **automatically** by a background poller (no manual API
  call required).

---

## 1. Features

- Full event CRUD over REST (`POST`, `GET`, `GET/{id}`, `PATCH`, `DELETE`).
- Event fields: title, description, start/end (timezone-aware), timezone,
  location, recurrence.
- Recurring events (daily / weekly / monthly, custom interval, end date or
  fixed occurrence count) stored as **real recurring series** in Google
  Calendar (one master event + `RRULE`), not as independent events.
- Two-way synchronisation:
  - API → PostgreSQL → Google Calendar (write-through).
  - Google Calendar → PostgreSQL (incremental polling with `syncToken`).
- Idempotent synchronisation (no duplicate rows / events on re-processing).
- OAuth 2.0 with automatic access-token refresh.
- Retry with exponential backoff for transient Google API failures.
- Soft-delete semantics so deletions propagate cleanly.
- Async database access (`asyncpg`) and non-blocking Google calls
  (`asyncio.to_thread`).
- Alembic migrations applied automatically on startup.
- Automatic Swagger docs at `/docs`.

---

## 2. Architecture

```
┌────────────┐   REST    ┌──────────────┐   asyncpg   ┌──────────────┐
│  Client    │ ────────► │   FastAPI    │ ──────────► │  PostgreSQL  │
└────────────┘           │   Routers    │             └──────────────┘
                         └──────┬───────┘                    ▲
                                │ EventService               │ SyncService
                                │ (write-through)            │ (poll)
                                ▼                            │
                         ┌──────────────┐   OAuth 2.0  ┌─────┴────────┐
                         │ Google       │ ◄──────────► │  Scheduler   │
                         │ Calendar API │              │ (APScheduler)│
                         └──────────────┘              └──────────────┘
```

Layers:

| Layer | Location | Responsibility |
|---|---|---|
| API | `app/api/routes` | HTTP endpoints, query params, status codes |
| Schemas | `app/schemas` | Pydantic request/response models & validation |
| Services | `app/services` | Business logic, Google client, OAuth, sync |
| Models | `app/models` | SQLAlchemy ORM models |
| Core | `app/core` | Settings, logging, RRULE helpers, exceptions |
| DB | `app/db` | Engine, session factory, declarative base |

### Project structure

```
app/
├── main.py                 # FastAPI app, lifespan, migrations, error handlers
├── core/
│   ├── config.py           # pydantic-settings configuration
│   ├── logging.py
│   ├── recurrence.py       # RRULE build/parse
│   └── exceptions.py
├── db/
│   ├── base.py             # Declarative Base + timestamp mixin
│   └── session.py          # async engine + session management
├── models/
│   ├── enums.py
│   ├── event.py
│   └── oauth_token.py
├── schemas/
│   └── event.py
├── services/
│   ├── google_calendar.py  # async wrapper around Google client
│   ├── oauth.py            # OAuth flow + credential refresh
│   ├── mapper.py           # ORM <-> Google resource mapping
│   ├── event_service.py    # CRUD + write-through sync
│   ├── sync_service.py     # Google -> DB pull + retry push
│   └── scheduler.py        # background polling job
└── api/
    ├── deps.py
    └── routes/
        ├── events.py
        ├── auth.py
        ├── sync.py
        └── health.py
alembic/                    # migration environment + versions
tests/                      # pytest suite
```

---

## 3. Requirements

- Python 3.12+
- PostgreSQL 14+
- A Google Cloud project with the **Google Calendar API** enabled and OAuth 2.0
  credentials (Web application).

---

## 4. Environment variables

Copy `.env.example` to `.env` and fill in your values.

| Variable | Description |
|---|---|
| `DATABASE_URL` | Async SQLAlchemy URL (`postgresql+asyncpg://user:pass@host:5432/db`) |
| `DATABASE_URL_SYNC` | Sync URL for Alembic (`postgresql+psycopg2://...`) |
| `RUN_MIGRATIONS_ON_STARTUP` | Run `alembic upgrade head` on startup (default `true`) |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | OAuth client credentials |
| `GOOGLE_REDIRECT_URI` | Must match the redirect URI registered in Google Cloud |
| `GOOGLE_CALENDAR_ID` | Calendar to sync (default `primary`) |
| `GOOGLE_SCOPES` | Space/comma separated scopes (default Calendar) |
| `SYNC_POLL_INTERVAL_SECONDS` | Poll interval for Google → DB (default `30`) |
| `SYNC_LOOKBACK_MINUTES` | Window for a full resync (default `10080` = 7 days) |
| `SYNC_ENABLED` | Enable the background poller |
| `DEFAULT_TIMEZONE` | Timezone used when a request omits one |
| `LOG_LEVEL` | Python log level |

---

## 5. Google Cloud OAuth setup

1. Go to <https://console.cloud.google.com/> and create (or select) a project.
2. **APIs & Services → Library** → enable **Google Calendar API**.
3. **APIs & Services → OAuth consent screen** → configure an *External* app and
   add your Google account as a **test user**.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorised redirect URI: `http://localhost:8000/auth/callback`
5. Copy the **Client ID** and **Client secret** into `.env`.

Then authorise once:

```bash
# Open in a browser; you will be redirected to Google's consent screen.
http://localhost:8000/auth/login
```

After consent, the refresh token is stored in the `oauth_tokens` table and the
background synchroniser becomes active. Check with `GET /auth/status`.

---

## 6. Running

### Option A — Docker Compose (recommended)

```bash
cp .env.example .env          # add GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET
docker compose up --build
```

This starts PostgreSQL and the API. Migrations run automatically on startup.

### Option B — Local

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env          # configure DATABASE_URL + Google credentials

# Ensure the database exists, then:
alembic upgrade head          # or let the app do it on startup
uvicorn app.main:app --reload
```

Open <http://localhost:8000/docs> for Swagger UI.

---

## 7. API reference

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/events` | Create a normal or recurring event |
| `GET` | `/events` | List events (filters + pagination) |
| `GET` | `/events/{id}` | Get a single event |
| `PATCH` | `/events/{id}` | Update an event |
| `DELETE` | `/events/{id}` | Delete an event (`?hard=true` to purge) |
| `GET` | `/auth/login` | Start OAuth consent |
| `GET` | `/auth/callback` | OAuth redirect handler |
| `GET` | `/auth/status` | Connection status |
| `POST` | `/sync/pull` | Manually trigger Google → DB pull |
| `POST` | `/sync/push` | Retry failed local → Google pushes |
| `GET` | `/health` | DB + Google connectivity |

### Create a normal event

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Project kickoff",
    "description": "Kickoff meeting",
    "start_time": "2025-02-10T09:00:00+00:00",
    "end_time": "2025-02-10T10:00:00+00:00",
    "timezone": "UTC",
    "location": "Room 4"
  }'
```

### Create a recurring event (weekly, 10 occurrences)

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Weekly standup",
    "start_time": "2025-02-10T09:00:00+00:00",
    "end_time": "2025-02-10T09:15:00+00:00",
    "timezone": "UTC",
    "recurrence": { "frequency": "WEEKLY", "interval": 1, "count": 10 }
  }'
```

A raw rule is also accepted via `recurrence_rule`, e.g.
`"RRULE:FREQ=MONTHLY;INTERVAL=2;UNTIL=20251231T000000Z"`.

### Update / delete

```bash
curl -X PATCH http://localhost:8000/events/1 \
  -H "Content-Type: application/json" \
  -d '{"title": "Renamed", "location": "Room 7"}'

curl -X DELETE http://localhost:8000/events/1
```

`PATCH` uses partial-update semantics. `DELETE` performs a soft delete by
default (sets `status = cancelled`); pass `?hard=true` to remove the row.

### List with filters

```bash
curl "http://localhost:8000/events?limit=20&offset=0&start_from=2025-01-01T00:00:00Z"
```

---

## 8. Synchronisation mechanism

### API → Google → DB (write-through)

1. On `POST/PATCH/DELETE`, `EventService` writes the change to PostgreSQL first.
2. It then calls Google Calendar (`insert`, `patch`, `delete`).
3. On success, the row is updated with the Google `id`, `etag`, timestamps and
   marked `sync_status = synced`, then committed.
4. On a Google failure, the row is kept and marked `sync_status = failed`; the
   API returns `502`. A retry pass (`/sync/push` and the background job) re-pushes
   failed rows.

**Idempotent create:** the API generates the Google event `id` up front
(lowercase base32hex) and supplies it to `events.insert`. A retry reuses the same
id, so Google never creates a duplicate; a `409` is reconciled by fetching the
existing event.

### Google → DB (background pull)

A background APScheduler job runs every `SYNC_POLL_INTERVAL_SECONDS`:

1. Load the stored `syncToken` (per account).
2. Call `events.list(syncToken=...)` to fetch **only changed** items.
3. For each item:
   - `status == cancelled` → mark the matching row `cancelled`.
   - new `google_event_id` → insert.
   - existing with a new `etag` → update; unchanged `etag` → skip.
4. Persist the new `nextSyncToken` for the next incremental run.
5. If Google returns `410 Gone` (token expired), the token is cleared and a
   bounded full resync (`SYNC_LOOKBACK_MINUTES`) runs once.

Recurring **instances** (items with `recurringEventId`) are intentionally skipped
so that a series is always represented by its single master row.

**Expected delay:** up to one poll interval (default 30s) for Google-originated
changes. API-originated changes are immediate (synchronous write-through).

### Loop & duplicate prevention

- Sync-originated writes never call Google (they only update the DB), so there
  is no echo loop.
- `google_event_id` is `UNIQUE`; reprocessing the same item cannot duplicate.
- `etag` comparison skips unchanged events.
- `sync_status` (`synced` / `pending` / `failed`) tracks state and drives retries.

---

## 9. Database schema

### `events`

| Column | Type | Notes |
|---|---|---|
| `id` | integer PK | local identifier |
| `google_event_id` | varchar(1024) | **unique**, maps to Google event |
| `title` | varchar(1024) | not null |
| `description` | text | nullable |
| `location` | varchar(1024) | nullable |
| `start_time` / `end_time` | timestamptz | not null, `end_time >= start_time` |
| `timezone` | varchar(64) | IANA timezone |
| `recurrence_rule` | text | full `RRULE` (nullable) |
| `status` | varchar(20) | `ACTIVE` / `CANCELLED` |
| `sync_status` | varchar(20) | `SYNCED` / `PENDING` / `FAILED` |
| `etag` | varchar(255) | change detection |
| `last_synced_at` | timestamptz | last successful sync |
| `created_at` / `updated_at` | timestamptz | server-managed |

Indexes: unique `google_event_id`, `status`, composite `(status, updated_at)`.

### `oauth_tokens`

Stores credentials per account (`account_email` unique): access/refresh tokens,
expiry, scopes, and the incremental `syncToken` (+ optional push-channel fields
for multi-account / webhook extensions).

---

## 10. Migrations

- Defined with `alembic` in `alembic/versions/`.
- Applied automatically on startup (`RUN_MIGRATIONS_ON_STARTUP=true`).
- Generate a new migration after changing an ORM model:

```bash
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```

The `alembic/env.py` uses `DATABASE_URL_SYNC` and imports all models so
autogenerate detects changes.

---

## 11. Testing

```bash
pytest -q
```

The suite uses an in-memory SQLite database and a fake Google client, covering:

- RRULE build/parse and schema validation.
- ORM ↔ Google resource mapping.
- Event create/update/delete write-through (with a fake Google client).
- Google → DB insert / idempotent re-processing / etag updates / cancellation.
- Recurring-instance skipping and full-pull token handling.

---

## 12. Error handling

| Situation | Behaviour |
|---|---|
| Validation error | `422` (Pydantic) |
| Event not found / cancelled | `404` |
| Google API failure on write | `502`, row kept as `failed`, retried later |
| Google `404/410` on delete | treated as already deleted (idempotent) |
| Google `429/5xx` | exponential-backoff retry (max 3) |
| Expired access token | refreshed automatically before the call |
| `syncToken` invalidated (`410`) | full resync within the lookback window |
| No OAuth credentials | reads still work; writes return `502`; sync disabled |

---

## 13. Known limitations & assumptions

- One primary calendar is synced by default; the schema/flow is ready for
  multiple accounts but the UI flow is single-account.
- Change propagation from Google is poll-based (≤ poll interval). Webhook
  (`events.watch`) support is prepared in the schema but not enabled.
- Recurring series are represented by their master event; individual-occurrence
  overrides are not persisted separately (bonus scope).
- OAuth credentials are stored in the database; production deployments should
  encrypt them (KMS/secret manager) and restrict DB access.
- Google API quotas apply; calls are retried with backoff but very large
  calendars may require tuning `maxResults`/lookback.

---

## 14. Demo

> Add the demonstration video link here before submitting.
