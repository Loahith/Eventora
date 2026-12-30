# Eventora

Plan events that fill the room. Eventora is a full-stack event management platform
Eventora is a full-stack event management platform: events, venues, resources, budgets, sponsors, vendors,
tickets, attendance, notifications and forecasting, with role-based workspaces for
Organizers, Admins, Vendors and Attendees.

**Stack:** React 19 + Vite, FastAPI, MongoDB Atlas, PyMongo, JWT, bcrypt, APScheduler.

## Project Structure

```text
Eventora/
├── client/                  # React + Vite frontend
│   ├── .env.example         # Frontend environment template
│   ├── package.json
│   └── src/
│       ├── api.js           # Centralized API client (timeouts, auth headers, error handling)
│       ├── theme.css        # Eventora violet/amber design layer (Sora + DM Sans)
│       └── *.jsx / *.css    # Role-based pages and modules
└── server/                  # FastAPI + MongoDB Atlas backend
    ├── .env.example         # Backend environment template
    ├── main.py              # App entry point, lifespan, indexes, CORS, routers
    ├── database.py          # MongoDB Atlas connection setup
    ├── create_admin.py      # Initial Admin account bootstrap script
    ├── requirements.txt
    ├── requirements-dev.txt
    ├── routes/              # API routers (auth, events, venues, budgets, forecasting, ...)
    ├── scheduler/           # APScheduler reminder job with MongoDB lease lock
    ├── services/            # Notification & reminder services
    └── tests/               # Pytest + mongomock test suite
```

## Environment Setup

Copy the example files and fill in your local values (never commit real `.env` files):

- Backend: copy `server/.env.example` to `server/.env`
  - `MONGODB_URI` (required) — MongoDB Atlas connection string
  - `DB_NAME` (optional, default: `eventora`) — MongoDB database name
  - `JWT_SECRET` (required, ≥ 32 random characters) — JWT signing secret
  - `ALLOWED_ORIGINS` (optional, default: `http://localhost:5173,http://127.0.0.1:5173`) — comma-separated CORS origins
  - `ENABLE_SCHEDULER` (optional, default: `true`) — toggle in-process reminder scheduler
  - `SCHEDULER_LOCK_TTL_SECONDS` (optional, default: `1500`) — MongoDB lease TTL for reminder locking
- Frontend: copy `client/.env.example` to `client/.env`
  - `VITE_API_URL` (optional) — backend API base URL including `/api` (e.g. `http://127.0.0.1:8000/api`)

## Run It

Backend:
```bash
cd server
pip install -r requirements.txt
python create_admin.py
uvicorn main:app --reload
```

Frontend:
```bash
cd client
npm install
npm run dev
```

API docs: http://localhost:8000/docs

## Testing & Verification

Backend tests (isolated with `mongomock`, no Atlas required):
```bash
cd server
pip install -r requirements-dev.txt
pytest -v
```

Frontend lint and production build:
```bash
cd client
npm run lint
npm run build
```

## What's new in this version
- New identity, name and violet/amber design system (`client/src/theme.css`), Sora + DM Sans type
- Visible keyboard focus, reduced-motion support, mobile-safe tables
- Centralized API client usage across all frontend modules (fixed hardcoded production fallback in `Attendance.jsx`)
- Integrated `GET /api/forecasting/v2/attendance`: Holt linear smoothing trend forecast with historical series, 80% prediction interval, and configurable planning buffer
- MongoDB-backed atomic lease lock for APScheduler reminder jobs (`scheduler_locks` collection) and `ENABLE_SCHEDULER` toggle
- Database name defaults to `eventora`; set `DB_NAME` in `server/.env` to override it
