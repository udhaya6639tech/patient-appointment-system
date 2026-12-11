# MediQueue Pro — Patient Appointment Scheduling & Queue Management System

A full-stack healthcare SaaS web application built with **Python 3, Flask, SQLite, Bootstrap 5, Chart.js, and Lucide Icons**.

## Features

- **Landing Page**: Modern healthcare SaaS homepage with live database stats, features, workflow guide, and role portals.
- **Patient Portal**: Registration, secure login, doctor search & department filtering, real-time slot booking, duplicate & past-date prevention, unique queue token generation, live queue position & wait-time tracker, appointment history, profile updates, and notifications.
- **Doctor Console**: Separate login, daily queue management, Call Next Patient, Start Consultation (`IN CONSULTATION`), Complete (`COMPLETED`), Skip (`SKIPPED`), weekly availability schedule management, and analytics.
- **Admin Dashboard**: Real-time hospital statistics, doctor CRUD (with safe deletion), department management, patient search & account toggling, queue monitoring, and Chart.js analytics.
- **Live Queue Board**: Auto-refreshing token board with separate queues per doctor and date.
- **Security**: Werkzeug password hashing, session-based auth, role-based access control, parameterized SQL queries, and CSRF protection.

## Installation & Setup

```bash
cd patient-appointment-system
pip install -r requirements.txt
python scripts/init_db.py
python app.py
```

Open your browser to: **http://127.0.0.1:5000**

## Default Login Credentials (Seeded by `scripts/init_db.py`)

| Role | Email | Password |
|------|-------|----------|
| **Admin** | `admin@pulsecare.com` | `Admin@123` |
| **Doctor** | `aarav.sharma@pulsecare.com` | `Doctor@123` |
| **Patient** | `aisha.verma@example.com` | `Patient@123` |

> You can override the default admin credentials using `ADMIN_EMAIL` and `ADMIN_PASSWORD` environment variables before running `scripts/init_db.py`.

## Database Schema (`hospital.db`)

1. `patients` — Patient profiles and hashed credentials.
2. `doctors` — Doctor profiles, specialization, fees, average consultation duration, and hashed credentials.
3. `admins` — Hospital administrator accounts.
4. `departments` — Clinical departments with color & icon metadata.
5. `doctor_availability` — Per-doctor weekly schedule (`day_of_week`, `start_time`, `end_time`, `slot_duration_minutes`).
6. `appointments` — Scheduled appointments with unique `appointment_code` and active slot uniqueness constraint.
7. `queue` — Sequential token numbers per `(doctor_id, queue_date)` with live status tracking.
8. `notifications` — In-app notifications for patients, doctors, and admins.

## Running Automated Tests

```bash
pytest -v
```
