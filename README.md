<p align="center">
  <img src="client/public/eventora-logo.png" alt="Eventora Logo" width="380" />
</p>

<h3 align="center">Plan events that fill the room.</h3>

<p align="center">
  A full-stack, role-based event management ecosystem built with <strong>React 19 + Vite</strong>, <strong>FastAPI</strong>, and <strong>MongoDB Atlas</strong> — covering event lifecycles, public discovery, QR ticketing, waitlists, vendor bookings, exact-Decimal finance, sponsorships, operations, feedback analytics, and forecasting.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/React-19.2-5425C8?style=flat-square&logo=react&logoColor=white" alt="React 19" />
  <img src="https://img.shields.io/badge/Vite-8.3-7545E8?style=flat-square&logo=vite&logoColor=white" alt="Vite" />
  <img src="https://img.shields.io/badge/FastAPI-0.162-16B66A?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/MongoDB-Atlas-13B9C3?style=flat-square&logo=mongodb&logoColor=white" alt="MongoDB Atlas" />
  <img src="https://img.shields.io/badge/Tests-54%2F54%20Passed-16B66A?style=flat-square&logo=pytest&logoColor=white" alt="Tests" />
  <img src="https://img.shields.io/badge/License-MIT-171735?style=flat-square" alt="MIT License" />
</p>

---

## ✨ Key Features

### 🎭 Role-Based Workspaces
| Role | Capabilities |
| :--- | :--- |
| **Admin** | Event approval queue, category CRUD, vendor verification, user & role control, financial audit logs, feedback moderation, integration health monitoring |
| **Organizer** | Full event lifecycle (`DRAFT → SUBMITTED → APPROVED → PUBLISHED → ONGOING → COMPLETED`), venue conflict checks, ticket categories, waitlist promotion, vendor bookings, exact-Decimal budgets, sponsorship packages, tasks & readiness score, session scheduling, announcements, analytics, forecasting |
| **Vendor** | Vendor profile & approval status, booking requests, quotation submission, assigned events, schedule management |
| **Attendee** | Public marketplace discovery, bookmarks, event registration, digital QR tickets, waitlist joining & offer acceptance, payment history & refund requests, session schedules, announcements, incident reporting, anonymous/named feedback |

### 🚀 Platform Modules
- **Public Event Marketplace:** Unauthenticated discovery from the sign-in screen with featured/upcoming/popular/recent highlights, debounced search, category chips, price/format/availability filters, sorting, pagination, event detail modal, sharing, and bookmarking.
- **Event Lifecycle & Approval Workflow:** Safe validated state transitions, mandatory rejection/change-request reasons, complete `approval_history` audit trail, event duplication, cancellation, and archiving.
- **Ticketing, QR Check-In & Waitlists:** Multiple ticket types with atomic conditional inventory reservation (prevents overselling), opaque `ticket_id` QR codes, atomic check-in/check-out/revocation, and queue-ordered waitlist promotion with expiry deadlines.
- **Payments, Refunds & Exact-Decimal Finance:** Razorpay-ready payment abstraction (HMAC-SHA256 verification, webhook idempotency, **never** simulates payment success), refund review workflow, vendor booking/quotation lifecycle with overlap conflict prevention, sponsorship packages with atomic slot claiming, and Python `Decimal` financial summaries.
- **Operations, Communication & Feedback:** Operational checklists with readiness %, room-overlap-safe session schedules, targeted announcements, per-user notification preferences, incident tracking, and real MongoDB feedback analytics with anonymous masking.
- **Forecasting & Resource Optimization:** Both baseline event-type forecasting (`v1`) and **Holt linear smoothing trend forecasting** (`v2`) with historical series, 80% prediction intervals, and configurable planning buffers.
- **Premium SaaS Dashboard:** Deep navy sidebar (`#171735`), purple primary accent (`#5425C8`), custom 2.5D/3D WebP card illustrations, interactive monthly calendar, Recharts analytics, route-level `React.lazy` code splitting (77% smaller initial bundle), and responsive mobile drawer.

---

## 🛠️ Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 19, Vite 8, React Router 7, Lucide React, Recharts, `html5-qrcode`, `jspdf`, `jspdf-autotable` |
| **Backend** | Python 3.12, FastAPI, Uvicorn, PyMongo, Pydantic, JWT (`PyJWT`), `bcrypt`, `APScheduler`, `qrcode[pil]` |
| **Database** | MongoDB Atlas (with unique, partial, compound, and text/query indexes) |
| **Testing** | `pytest`, `httpx`, `mongomock`, ESLint 10 |

---

## 📂 Project Structure

```text
Eventora/
├── client/                         # React 19 + Vite frontend
│   ├── .env.example                # Frontend environment template
│   ├── public/
│   │   ├── eventora-logo.png       # Brand wordmark logo
│   │   ├── eventora-icon.png       # Sidebar icon mark
│   │   ├── eventora-favicon.png    # Browser tab favicon
│   │   └── images/dashboard/       # 12 custom 2.5D/3D WebP illustrations
│   └── src/
│       ├── api.js                  # Centralized API client (auth, timeouts, errors)
│       ├── Dashboard.jsx           # Main workspace + lazy-loaded route hub
│       ├── DashboardIllustrations.jsx
│       ├── DashboardPremium.css    # SaaS theme layer
│       ├── Marketplace.jsx         # Public event discovery & details
│       ├── EventLifecycle.jsx      # Lifecycle, approvals & category admin
│       ├── TicketHub.jsx           # Ticket types, waitlists & payments
│       ├── FinanceHub.jsx          # Exact-Decimal finance, bookings & audit logs
│       ├── OperationsHub.jsx       # Tasks, sessions, announcements & feedback
│       ├── ProductionHub.jsx       # Analytics, assistant, account & admin center
│       └── ...                     # Events, Venues, Attendance, Budget, Forecasting, Reports
└── server/                         # FastAPI + MongoDB Atlas backend
    ├── .env.example                # Backend environment template
    ├── main.py                     # App entry point, lifespan, indexes, CORS, routers
    ├── database.py                 # MongoDB Atlas connection (with hostname SRV guard)
    ├── create_admin.py             # Initial Admin bootstrap script
    ├── seed_demo.py                # Idempotent demo data seeder
    ├── scheduler/                  # APScheduler reminder job + MongoDB atomic lease lock
    ├── services/                   # Notification & reminder services
    ├── routes/                     # 24 modular FastAPI route modules
    └── tests/                      # 14 pytest suites (54 passing tests)
```

---

## ⚡ Quick Start

### 1. Clone the repository
```bash
git clone https://github.com/Loahith/Eventora.git
cd Eventora
```

### 2. Backend setup
```bash
cd server
python -m venv .venv
.\.venv\Scripts\activate          # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
cp .env.example .env              # Fill in MONGODB_URI and a 32+ char JWT_SECRET
```

Create an initial Admin account (and optionally seed demo data):
```bash
python create_admin.py
python seed_demo.py               # Optional: idempotent demo dataset
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Frontend setup
```bash
cd ../client
npm install
cp .env.example .env              # Default: VITE_API_URL=http://127.0.0.1:8000/api
npm run dev
```

- **Frontend:** http://127.0.0.1:5173/
- **API Docs (Swagger):** http://127.0.0.1:8000/docs
- **DB Health Check:** http://127.0.0.1:8000/api/db-health

---

## ⚙️ Environment Variables

### Backend (`server/.env`)
| Variable | Required | Description |
| :--- | :---: | :--- |
| `MONGODB_URI` | Yes | MongoDB Atlas connection string |
| `DB_NAME` | No | Database name (default: `eventora`) |
| `JWT_SECRET` | Yes | Secret signing key (minimum 32 random characters) |
| `ALLOWED_ORIGINS` | No | Comma-separated CORS origins (default: localhost:5173) |
| `ENABLE_SCHEDULER` | No | Toggle in-process APScheduler (`true` / `false`) |
| `SCHEDULER_LOCK_TTL_SECONDS` | No | MongoDB lease lock TTL for multi-worker safety (`1500`) |
| `RAZORPAY_KEY_ID` / `SECRET` / `WEBHOOK_SECRET` | No | Optional Razorpay test/live credentials |
| `SMTP_HOST` / `PORT` / `USER` / `PASSWORD` | No | Optional outbound SMTP email credentials |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | No | Optional external LLM key (falls back to DB-grounded assistant) |

### Frontend (`client/.env`)
| Variable | Required | Description |
| :--- | :---: | :--- |
| `VITE_API_URL` | No | Backend API base URL including `/api` |

---

## 🧪 Testing & Build

```bash
# Backend — 14 test suites (isolated with mongomock, no Atlas required)
cd server
pytest -v

# Frontend — lint & production build
cd client
npm run lint
npm run build
```

| Check | Status |
| :--- | :--- |
| Backend `pytest -v` | ✅ **54 / 54 passed** |
| New Stage 2–5 & Hub ESLint | ✅ **0 errors, 0 warnings** |
| Vite Production Build | ✅ **Built in ~2.8s**, zero chunk-size warnings (`434 kB` main bundle) |

---

## 🔐 Security Highlights
- `bcrypt` password hashing (12 rounds) and HS256 JWT tokens with 24h expiry.
- Role-based and object-level ownership enforcement in every backend route (IDOR protection).
- MongoDB atomic conditional updates for ticket inventory, waitlist promotion, sponsorship slots, and scheduler lease locks.
- HMAC-SHA256 payment & webhook signature verification with idempotent replay protection.
- Public marketplace never exposes draft, submitted, rejected, archived, or cancelled events.
- Secrets are excluded via `.gitignore`; only `.env.example` templates are committed.

---

## 📄 License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.

## 👤 Profile
- Developed by <strong>Loahith V</strong>
- V.S.B ENGINEERING COLLEGE
