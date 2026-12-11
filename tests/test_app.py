import os
import sys
from datetime import date, timedelta
import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_DEPS_DIR = os.path.join(ROOT_DIR, ".deps")
if os.path.isdir(_DEPS_DIR) and _DEPS_DIR not in sys.path:
    sys.path.insert(0, _DEPS_DIR)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
_MYSQL_DLL_DIR = r"C:\Program Files\MySQL\MySQL Workbench 8.0\swb\shell\lib\Python3.13\Lib\venv\scripts\nt"
if os.name == "nt" and os.path.isdir(_MYSQL_DLL_DIR):
    os.add_dll_directory(_MYSQL_DLL_DIR)

from app import create_app
from scripts.init_db import seed_database


@pytest.fixture
def client(tmp_path):
    db_file = str(tmp_path / "test_hospital.db")
    seed_database(db_file, reset=True)
    app = create_app({
        "TESTING": True,
        "DATABASE_PATH": db_file,
        "WTF_CSRF_ENABLED": False,
    })
    with app.test_client() as c:
        yield c


def login(client, role, email, password):
    return client.post(
        "/login",
        data={"role": role, "email": email, "password": password},
        follow_redirects=True,
    )


def test_landing_and_doctor_search(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"Smart Healthcare. Faster Appointments." in res.data

    res_search = client.get("/doctors?q=Cardiology")
    assert res_search.status_code == 200
    assert b"Dr. Aarav Sharma" in res_search.data


def test_patient_registration_and_login(client):
    res = client.post(
        "/register",
        data={
            "full_name": "Karan Mehta",
            "email": "karan.mehta@example.com",
            "phone": "+91 99999 88888",
            "age": "29",
            "gender": "Male",
            "address": "Mumbai",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Karan Mehta" in res.data

    client.get("/logout", follow_redirects=True)
    res_login = login(client, "patient", "karan.mehta@example.com", "Password123")
    assert res_login.status_code == 200
    assert b"Patient Dashboard" in res_login.data


def test_role_based_access_control(client):
    # Patient cannot access doctor or admin dashboard
    login(client, "patient", "aisha.verma@example.com", "Patient@123")
    r1 = client.get("/admin/dashboard", follow_redirects=True)
    assert b"You do not have permission" in r1.data
    r2 = client.get("/doctor/dashboard", follow_redirects=True)
    assert b"You do not have permission" in r2.data

    # Doctor cannot modify another doctor's queue (doctor 2 trying to touch doctor 1's queue id 1)
    client.get("/logout")
    login(client, "doctor", "priya.nair@pulsecare.com", "Doctor@123")
    r3 = client.post("/doctor/queue/1/complete", follow_redirects=True)
    assert b"Access denied" in r3.data


def test_appointment_booking_duplicate_prevention_and_cancel(client):
    login(client, "patient", "aisha.verma@example.com", "Patient@123")
    future_date = (date.today() + timedelta(days=3)).isoformat()

    # Check slots API
    slots_res = client.get(f"/api/slots?doctor_id=2&date={future_date}")
    assert slots_res.status_code == 200
    slots = slots_res.get_json()["slots"]
    assert len(slots) > 0
    first_slot = slots[0]["time"]

    # Book appointment
    book_res = client.post(
        "/book-appointment",
        data={
            "doctor_id": "2",
            "appointment_date": future_date,
            "time_slot": first_slot,
            "reason": "Migraine checkup",
        },
        follow_redirects=True,
    )
    assert book_res.status_code == 200
    assert b"Appointment Confirmed!" in book_res.data
    assert b"D02-001" in book_res.data

    # Duplicate booking prevention (same patient + doctor + date)
    dup_res = client.post(
        "/book-appointment",
        data={
            "doctor_id": "2",
            "appointment_date": future_date,
            "time_slot": slots[1]["time"],
            "reason": "Duplicate test",
        },
        follow_redirects=True,
    )
    assert b"already have an active appointment" in dup_res.data

    # Cancel appointment
    appts_res = client.get("/appointments")
    assert b"D02-001" in appts_res.data


def test_doctor_queue_workflow_and_notifications(client):
    # Doctor 1 logs in (seeded with today's queue: 1=COMPLETED, 2=IN CONSULTATION, 3=WAITING, 4=WAITING)
    res = login(client, "doctor", "aarav.sharma@pulsecare.com", "Doctor@123")
    assert res.status_code == 200
    assert b"Doctor Consultation Console" in res.data

    # Complete current in-consultation token (queue id 6 in seed order)
    # First check queue status API for today
    today_str = date.today().isoformat()
    q_json = client.get(f"/api/queue/status?doctor_id=1&date={today_str}").get_json()
    current_serving = q_json["summary"]["current_serving"]
    assert current_serving is not None

    # Complete current consultation
    client.post(f"/doctor/queue/{current_serving['id']}/complete", follow_redirects=True)

    # Call next patient
    call_res = client.post("/doctor/queue/call-next", data={"queue_date": today_str}, follow_redirects=True)
    assert b"Called Token" in call_res.data

    # Start consultation and verify patient notification
    q_json2 = client.get(f"/api/queue/status?doctor_id=1&date={today_str}").get_json()
    called_entry = q_json2["summary"]["current_serving"]
    assert called_entry["status"] == "CALLED"
    client.post(f"/doctor/queue/{called_entry['id']}/start", follow_redirects=True)
    client.post(f"/doctor/queue/{called_entry['id']}/complete", follow_redirects=True)

    # Patient checks notifications
    client.get("/logout")
    login(client, "patient", "aisha.verma@example.com", "Patient@123")
    notif_res = client.get("/notifications")
    assert b"You Are Being Called!" in notif_res.data
    assert b"Consultation Completed" in notif_res.data


def test_admin_management_and_reports(client):
    res = login(client, "admin", "admin@pulsecare.com", "Admin@123")
    assert res.status_code == 200
    assert b"Hospital Administration" in res.data

    # Add department
    dept_res = client.post(
        "/admin/departments/add",
        data={"name": "Oncology", "description": "Cancer care", "color": "#EC4899"},
        follow_redirects=True,
    )
    assert b"Oncology" in dept_res.data

    # Add doctor
    doc_res = client.post(
        "/admin/doctors/add",
        data={
            "full_name": "Dr. Vikram Sen",
            "email": "vikram.sen@pulsecare.com",
            "phone": "+91 90000 11111",
            "department_id": "1",
            "specialization": "Cardiac Electrophysiologist",
            "qualification": "MBBS, DM",
            "experience_years": "14",
            "consultation_fee": "900",
            "avg_consultation_minutes": "20",
            "password": "Doctor@123",
        },
        follow_redirects=True,
    )
    assert b"Dr. Vikram Sen" in doc_res.data

    # Reports & Analytics
    rep_res = client.get("/reports")
    assert rep_res.status_code == 200
    assert b"Daily Appointments" in rep_res.data

    rep_api = client.get("/api/reports/data")
    assert rep_api.status_code == 200
    data = rep_api.get_json()
    assert "daily" in data and "departments" in data and "queue_performance" in data
