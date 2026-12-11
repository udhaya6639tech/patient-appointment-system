from datetime import datetime, date, timedelta
import random
import string
from werkzeug.security import generate_password_hash, check_password_hash


def create_notification(db, user_role, user_id, title, message, notif_type="info"):
    """Insert an in-app notification for a user."""
    db.execute(
        """
        INSERT INTO notifications (user_role, user_id, title, message, notif_type)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_role, user_id, title, message, notif_type),
    )


def get_notifications(db, user_role, user_id, limit=25):
    """Fetch recent notifications for a user."""
    return db.execute(
        """
        SELECT * FROM notifications
        WHERE user_role = ? AND user_id = ?
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (user_role, user_id, limit),
    ).fetchall()


def get_unread_notification_count(db, user_role, user_id):
    """Return count of unread notifications for a user."""
    row = db.execute(
        """
        SELECT COUNT(*) AS cnt FROM notifications
        WHERE user_role = ? AND user_id = ? AND is_read = 0
        """,
        (user_role, user_id),
    ).fetchone()
    return row["cnt"] if row else 0


def mark_notifications_read(db, user_role, user_id, notif_id=None):
    """Mark one or all notifications as read for a user."""
    if notif_id:
        db.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_role = ? AND user_id = ?",
            (notif_id, user_role, user_id),
        )
    else:
        db.execute(
            "UPDATE notifications SET is_read = 1 WHERE user_role = ? AND user_id = ?",
            (user_role, user_id),
        )
    db.commit()


# ---------------------------------------------------------------------------
# Authentication & Users
# ---------------------------------------------------------------------------

def register_patient(db, full_name, email, phone, age, gender, address, password):
    """Register a new patient with hashed password."""
    existing = db.execute("SELECT id FROM patients WHERE lower(email) = lower(?)", (email,)).fetchone()
    if existing:
        return None, "An account with this email already exists."
    pw_hash = generate_password_hash(password, method="pbkdf2:sha256")
    cur = db.execute(
        """
        INSERT INTO patients (full_name, email, phone, age, gender, address, password_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (full_name.strip(), email.strip().lower(), phone.strip(), int(age), gender, address.strip(), pw_hash),
    )
    patient_id = cur.lastrowid
    create_notification(
        db,
        "patient",
        patient_id,
        "Welcome to PulseCare!",
        "Your patient account is ready. Book an appointment anytime and track your live queue token.",
        "success",
    )
    db.commit()
    return patient_id, None


def authenticate_user(db, role, email, password):
    """Authenticate a patient, doctor, or admin by email and password."""
    table_map = {
        "patient": "patients",
        "doctor": "doctors",
        "admin": "admins",
    }
    table = table_map.get(role)
    if not table:
        return None
    user = db.execute(
        f"SELECT * FROM {table} WHERE lower(email) = lower(?) AND is_active = 1",
        (email.strip(),),
    ).fetchone()
    if user and check_password_hash(user["password_hash"], password):
        return user
    return None


def get_user_by_id(db, role, user_id):
    """Fetch user record by role and ID."""
    if role == "patient":
        return db.execute("SELECT * FROM patients WHERE id = ?", (user_id,)).fetchone()
    if role == "doctor":
        return db.execute(
            """
            SELECT d.*, dept.name AS department_name, dept.color AS department_color
            FROM doctors d
            JOIN departments dept ON d.department_id = dept.id
            WHERE d.id = ?
            """,
            (user_id,),
        ).fetchone()
    if role == "admin":
        return db.execute("SELECT * FROM admins WHERE id = ?", (user_id,)).fetchone()
    return None


# ---------------------------------------------------------------------------
# Departments & Doctors
# ---------------------------------------------------------------------------

def get_all_departments(db):
    """Return all departments with active doctor count."""
    return db.execute(
        """
        SELECT dept.*, COUNT(d.id) AS doctor_count
        FROM departments dept
        LEFT JOIN doctors d ON d.department_id = dept.id AND d.is_active = 1
        GROUP BY dept.id
        ORDER BY dept.name ASC
        """
    ).fetchall()


def get_doctors(db, search_query="", department_id=None, include_inactive=False):
    """Return doctors filtered by search query and department."""
    sql = """
        SELECT d.*, dept.name AS department_name, dept.color AS department_color, dept.icon AS department_icon
        FROM doctors d
        JOIN departments dept ON d.department_id = dept.id
        WHERE 1=1
    """
    params = []
    if not include_inactive:
        sql += " AND d.is_active = 1"
    if department_id:
        sql += " AND d.department_id = ?"
        params.append(int(department_id))
    if search_query:
        like = f"%{search_query.strip()}%"
        sql += " AND (d.full_name LIKE ? OR d.specialization LIKE ? OR dept.name LIKE ? OR d.qualification LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY d.full_name ASC"
    return db.execute(sql, params).fetchall()


def get_doctor_availability(db, doctor_id):
    """Fetch weekly availability schedule for a doctor."""
    return db.execute(
        """
        SELECT * FROM doctor_availability
        WHERE doctor_id = ?
        ORDER BY day_of_week ASC
        """,
        (doctor_id,),
    ).fetchall()


def generate_available_slots(db, doctor_id, date_str):
    """
    Compute available time slots for a doctor on a given YYYY-MM-DD date.
    Checks doctor_availability for that day_of_week and excludes already booked (non-cancelled) slots.
    Also excludes past time slots if date_str is today.
    """
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return [], "Invalid date format."

    today = date.today()
    if target_date < today:
        return [], "Cannot view or book slots for past dates."

    day_of_week = target_date.weekday()  # 0=Monday .. 6=Sunday
    avail = db.execute(
        """
        SELECT * FROM doctor_availability
        WHERE doctor_id = ? AND day_of_week = ? AND is_available = 1
        """,
        (doctor_id, day_of_week),
    ).fetchone()

    if not avail:
        return [], "Doctor is not available on the selected day."

    start_dt = datetime.strptime(avail["start_time"], "%H:%M")
    end_dt = datetime.strptime(avail["end_time"], "%H:%M")
    duration = int(avail["slot_duration_minutes"])

    booked_rows = db.execute(
        """
        SELECT time_slot FROM appointments
        WHERE doctor_id = ? AND appointment_date = ? AND status != 'CANCELLED'
        """,
        (doctor_id, date_str),
    ).fetchall()
    booked_set = {row["time_slot"] for row in booked_rows}

    now_time = datetime.now().time()
    slots = []
    cur = start_dt
    while cur + timedelta(minutes=duration) <= end_dt:
        slot_label = cur.strftime("%H:%M")
        is_past_today = (target_date == today) and (cur.time() <= now_time)
        slots.append(
            {
                "time": slot_label,
                "display": cur.strftime("%I:%M %p"),
                "available": (slot_label not in booked_set) and (not is_past_today),
                "booked": slot_label in booked_set,
                "past": is_past_today,
            }
        )
        cur += timedelta(minutes=duration)

    return slots, None


# ---------------------------------------------------------------------------
# Appointments & Token Generation
# ---------------------------------------------------------------------------

def _generate_appointment_code(date_str):
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
    compact = date_str.replace("-", "")
    return f"APT-{compact}-{suffix}"


def book_appointment(db, patient_id, doctor_id, appointment_date, time_slot, reason=""):
    """
    Validate and create an appointment + queue token atomically.
    Returns (appointment_dict, error_message).
    """
    doctor = get_user_by_id(db, "doctor", doctor_id)
    if not doctor or not doctor["is_active"]:
        return None, "Selected doctor is not available."

    # Validate date and slot availability
    slots, err = generate_available_slots(db, doctor_id, appointment_date)
    if err:
        return None, err

    matching_slot = next((s for s in slots if s["time"] == time_slot), None)
    if not matching_slot:
        return None, "Selected time slot is outside the doctor's availability."
    if matching_slot["booked"]:
        return None, "This time slot has already been booked. Please choose another slot."
    if matching_slot["past"]:
        return None, "Cannot book a time slot in the past."

    # Prevent duplicate active appointment for the same patient with same doctor on same date
    dup = db.execute(
        """
        SELECT id FROM appointments
        WHERE patient_id = ? AND doctor_id = ? AND appointment_date = ? AND status IN ('BOOKED', 'IN CONSULTATION')
        """,
        (patient_id, doctor_id, appointment_date),
    ).fetchone()
    if dup:
        return None, "You already have an active appointment with this doctor on the selected date."

    # Generate unique appointment code
    appt_code = _generate_appointment_code(appointment_date)
    while db.execute("SELECT id FROM appointments WHERE appointment_code = ?", (appt_code,)).fetchone():
        appt_code = _generate_appointment_code(appointment_date)

    # Next sequential token for (doctor_id, appointment_date)
    row = db.execute(
        """
        SELECT COALESCE(MAX(token_number), 0) AS max_tok
        FROM queue
        WHERE doctor_id = ? AND queue_date = ?
        """,
        (doctor_id, appointment_date),
    ).fetchone()
    token_number = int(row["max_tok"]) + 1
    token_display = f"D{int(doctor_id):02d}-{token_number:03d}"

    cur = db.execute(
        """
        INSERT INTO appointments (appointment_code, patient_id, doctor_id, department_id, appointment_date, time_slot, reason, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'BOOKED')
        """,
        (appt_code, patient_id, doctor_id, doctor["department_id"], appointment_date, time_slot, reason.strip()),
    )
    appointment_id = cur.lastrowid

    db.execute(
        """
        INSERT INTO queue (appointment_id, doctor_id, patient_id, queue_date, token_number, token_display, status)
        VALUES (?, ?, ?, ?, ?, ?, 'WAITING')
        """,
        (appointment_id, doctor_id, patient_id, appointment_date, token_number, token_display),
    )

    patient = get_user_by_id(db, "patient", patient_id)
    create_notification(
        db,
        "patient",
        patient_id,
        "Appointment Confirmed & Token Generated",
        f"Appointment {appt_code} with {doctor['full_name']} on {appointment_date} at {time_slot}. Your queue token is {token_display}.",
        "success",
    )
    create_notification(
        db,
        "doctor",
        doctor_id,
        "New Appointment Scheduled",
        f"Patient {patient['full_name']} booked slot {time_slot} on {appointment_date} (Token {token_display}).",
        "info",
    )
    db.commit()

    created = db.execute(
        """
        SELECT a.*, q.token_number, q.token_display, q.status AS queue_status,
               d.full_name AS doctor_name, d.specialization, dept.name AS department_name
        FROM appointments a
        JOIN queue q ON q.appointment_id = a.id
        JOIN doctors d ON a.doctor_id = d.id
        JOIN departments dept ON a.department_id = dept.id
        WHERE a.id = ?
        """,
        (appointment_id,),
    ).fetchone()
    return dict(created), None


def cancel_appointment(db, appointment_id, actor_role, actor_id):
    """Cancel an appointment and update its queue status."""
    appt = db.execute(
        """
        SELECT a.*, d.full_name AS doctor_name, q.token_display
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
        LEFT JOIN queue q ON q.appointment_id = a.id
        WHERE a.id = ?
        """,
        (appointment_id,),
    ).fetchone()
    if not appt:
        return False, "Appointment not found."

    if actor_role == "patient" and appt["patient_id"] != actor_id:
        return False, "Unauthorized to cancel this appointment."
    if actor_role == "doctor" and appt["doctor_id"] != actor_id:
        return False, "Unauthorized to cancel this appointment."
    if appt["status"] in ("COMPLETED", "CANCELLED"):
        return False, f"Appointment is already {appt['status'].lower()}."

    db.execute(
        "UPDATE appointments SET status = 'CANCELLED', updated_at = datetime('now') WHERE id = ?",
        (appointment_id,),
    )
    db.execute(
        "UPDATE queue SET status = 'CANCELLED' WHERE appointment_id = ?",
        (appointment_id,),
    )
    create_notification(
        db,
        "patient",
        appt["patient_id"],
        "Appointment Cancelled",
        f"Appointment {appt['appointment_code']} with {appt['doctor_name']} on {appt['appointment_date']} (Token {appt['token_display']}) was cancelled.",
        "warning",
    )
    create_notification(
        db,
        "doctor",
        appt["doctor_id"],
        "Appointment Cancelled",
        f"Appointment {appt['appointment_code']} on {appt['appointment_date']} (Token {appt['token_display']}) was cancelled.",
        "warning",
    )
    db.commit()
    return True, "Appointment cancelled successfully."


# ---------------------------------------------------------------------------
# Queue Management
# ---------------------------------------------------------------------------

def get_doctor_queue_summary(db, doctor_id, queue_date=None):
    """
    Retrieve real-time queue metrics and entries for a specific doctor and date.
    """
    q_date = queue_date or date.today().isoformat()
    doctor = get_user_by_id(db, "doctor", doctor_id)
    avg_mins = int(doctor["avg_consultation_minutes"]) if doctor else 15

    entries = db.execute(
        """
        SELECT q.*, a.appointment_code, a.time_slot, a.reason, a.status AS appointment_status,
               p.full_name AS patient_name, p.phone AS patient_phone, p.age AS patient_age, p.gender AS patient_gender
        FROM queue q
        JOIN appointments a ON q.appointment_id = a.id
        JOIN patients p ON q.patient_id = p.id
        WHERE q.doctor_id = ? AND q.queue_date = ?
        ORDER BY q.token_number ASC
        """,
        (doctor_id, q_date),
    ).fetchall()

    current_serving = None
    next_waiting = None
    waiting_list = []

    for row in entries:
        if row["status"] == "IN CONSULTATION":
            current_serving = dict(row)
        elif row["status"] == "CALLED" and current_serving is None:
            current_serving = dict(row)
        if row["status"] == "WAITING":
            waiting_list.append(dict(row))
            if next_waiting is None:
                next_waiting = dict(row)

    completed_count = sum(1 for r in entries if r["status"] == "COMPLETED")
    skipped_count = sum(1 for r in entries if r["status"] == "SKIPPED")
    cancelled_count = sum(1 for r in entries if r["status"] == "CANCELLED")

    return {
        "doctor_id": doctor_id,
        "doctor_name": doctor["full_name"] if doctor else "",
        "specialization": doctor["specialization"] if doctor else "",
        "department_name": doctor["department_name"] if doctor else "",
        "queue_date": q_date,
        "avg_consultation_minutes": avg_mins,
        "current_serving": current_serving,
        "next_waiting": next_waiting,
        "total_waiting": len(waiting_list),
        "completed_count": completed_count,
        "skipped_count": skipped_count,
        "cancelled_count": cancelled_count,
        "total_tokens": len(entries),
        "entries": [dict(r) for r in entries],
    }


def get_patient_queue_position(db, patient_id, queue_date=None):
    """
    Calculate a patient's active queue token, currently serving token,
    exact queue position, and estimated waiting time.
    """
    q_date = queue_date or date.today().isoformat()
    active_entry = db.execute(
        """
        SELECT q.*, a.appointment_code, a.time_slot, a.appointment_date,
               d.full_name AS doctor_name, d.specialization, d.avg_consultation_minutes,
               dept.name AS department_name
        FROM queue q
        JOIN appointments a ON q.appointment_id = a.id
        JOIN doctors d ON q.doctor_id = d.id
        JOIN departments dept ON d.department_id = dept.id
        WHERE q.patient_id = ? AND q.queue_date >= ? AND q.status IN ('WAITING', 'CALLED', 'IN CONSULTATION')
        ORDER BY q.queue_date ASC, q.token_number ASC
        LIMIT 1
        """,
        (patient_id, q_date),
    ).fetchone()

    if not active_entry:
        return None

    summary = get_doctor_queue_summary(db, active_entry["doctor_id"], active_entry["queue_date"])
    ahead_count = sum(
        1
        for e in summary["entries"]
        if e["token_number"] < active_entry["token_number"] and e["status"] in ("WAITING", "CALLED", "IN CONSULTATION")
    )

    if active_entry["status"] in ("CALLED", "IN CONSULTATION"):
        position = 0
        est_wait = 0
    else:
        position = ahead_count + 1
        est_wait = ahead_count * int(active_entry["avg_consultation_minutes"])

    return {
        "token_display": active_entry["token_display"],
        "token_number": active_entry["token_number"],
        "status": active_entry["status"],
        "queue_date": active_entry["queue_date"],
        "time_slot": active_entry["time_slot"],
        "appointment_code": active_entry["appointment_code"],
        "doctor_id": active_entry["doctor_id"],
        "doctor_name": active_entry["doctor_name"],
        "specialization": active_entry["specialization"],
        "department_name": active_entry["department_name"],
        "current_serving_token": summary["current_serving"]["token_display"] if summary["current_serving"] else "None",
        "queue_position": position,
        "estimated_wait_minutes": est_wait,
        "total_waiting": summary["total_waiting"],
    }


def doctor_call_next(db, doctor_id, queue_date=None):
    """
    Doctor calls the next WAITING patient in their own queue.
    If another patient is currently CALLED (not yet IN CONSULTATION), marks them SKIPPED or requires completion.
    """
    q_date = queue_date or date.today().isoformat()
    in_consult = db.execute(
        """
        SELECT * FROM queue
        WHERE doctor_id = ? AND queue_date = ? AND status = 'IN CONSULTATION'
        """,
        (doctor_id, q_date),
    ).fetchone()
    if in_consult:
        return None, f"Token {in_consult['token_display']} is currently in consultation. Complete it before calling the next patient."

    already_called = db.execute(
        """
        SELECT * FROM queue
        WHERE doctor_id = ? AND queue_date = ? AND status = 'CALLED'
        """,
        (doctor_id, q_date),
    ).fetchone()
    if already_called:
        return None, f"Token {already_called['token_display']} has already been called. Start consultation or skip them first."

    next_q = db.execute(
        """
        SELECT q.*, d.full_name AS doctor_name
        FROM queue q
        JOIN doctors d ON q.doctor_id = d.id
        WHERE q.doctor_id = ? AND q.queue_date = ? AND q.status = 'WAITING'
        ORDER BY q.token_number ASC
        LIMIT 1
        """,
        (doctor_id, q_date),
    ).fetchone()

    if not next_q:
        return None, "No waiting patients in the queue for today."

    db.execute(
        "UPDATE queue SET status = 'CALLED', called_at = datetime('now') WHERE id = ?",
        (next_q["id"],),
    )
    create_notification(
        db,
        "patient",
        next_q["patient_id"],
        "You Are Being Called!",
        f"Token {next_q['token_display']} is now called by {next_q['doctor_name']}. Please proceed to the consultation room.",
        "primary",
    )
    db.commit()
    return dict(next_q), None


def doctor_update_queue_status(db, doctor_id, queue_id, action):
    """
    Update a queue entry owned by doctor_id.
    Supported actions: 'start' (IN CONSULTATION), 'complete' (COMPLETED), 'skip' (SKIPPED), 'call' (CALLED).
    Ensures two doctors cannot modify each other's queues.
    """
    entry = db.execute(
        """
        SELECT q.*, d.full_name AS doctor_name
        FROM queue q
        JOIN doctors d ON q.doctor_id = d.id
        WHERE q.id = ?
        """,
        (queue_id,),
    ).fetchone()
    if not entry:
        return False, "Queue entry not found."
    if entry["doctor_id"] != doctor_id:
        return False, "Access denied: you cannot modify another doctor's queue."

    if action == "call":
        db.execute("UPDATE queue SET status = 'CALLED', called_at = datetime('now') WHERE id = ?", (queue_id,))
        create_notification(
            db,
            "patient",
            entry["patient_id"],
            "Doctor Called Your Token",
            f"Token {entry['token_display']} has been called by {entry['doctor_name']}.",
            "primary",
        )
    elif action == "start":
        db.execute(
            "UPDATE queue SET status = 'IN CONSULTATION', started_at = datetime('now') WHERE id = ?",
            (queue_id,),
        )
        db.execute(
            "UPDATE appointments SET status = 'IN CONSULTATION', updated_at = datetime('now') WHERE id = ?",
            (entry["appointment_id"],),
        )
    elif action == "complete":
        db.execute(
            "UPDATE queue SET status = 'COMPLETED', completed_at = datetime('now') WHERE id = ?",
            (queue_id,),
        )
        db.execute(
            "UPDATE appointments SET status = 'COMPLETED', updated_at = datetime('now') WHERE id = ?",
            (entry["appointment_id"],),
        )
        create_notification(
            db,
            "patient",
            entry["patient_id"],
            "Consultation Completed",
            f"Your consultation with {entry['doctor_name']} (Token {entry['token_display']}) is complete. Thank you for visiting PulseCare!",
            "success",
        )
    elif action == "skip":
        db.execute("UPDATE queue SET status = 'SKIPPED' WHERE id = ?", (queue_id,))
        db.execute(
            "UPDATE appointments SET status = 'SKIPPED', updated_at = datetime('now') WHERE id = ?",
            (entry["appointment_id"],),
        )
        create_notification(
            db,
            "patient",
            entry["patient_id"],
            "Token Skipped",
            f"Token {entry['token_display']} was marked as skipped by {entry['doctor_name']}. Please contact the reception desk.",
            "warning",
        )
    else:
        return False, "Invalid queue action."

    db.commit()
    return True, "Queue status updated."


# ---------------------------------------------------------------------------
# Reports & Analytics
# ---------------------------------------------------------------------------

def get_reports_data(db):
    """Aggregate real SQLite statistics for Chart.js reports."""
    # Daily appointments (last 14 days)
    daily_rows = db.execute(
        """
        SELECT appointment_date, COUNT(*) AS total
        FROM appointments
        WHERE appointment_date >= date('now', '-13 days')
        GROUP BY appointment_date
        ORDER BY appointment_date ASC
        """
    ).fetchall()

    # Weekly appointments (last 8 weeks)
    weekly_rows = db.execute(
        """
        SELECT strftime('%Y-W%W', appointment_date) AS week_label, COUNT(*) AS total
        FROM appointments
        WHERE appointment_date >= date('now', '-56 days')
        GROUP BY week_label
        ORDER BY week_label ASC
        """
    ).fetchall()

    # Monthly appointments (last 6 months)
    monthly_rows = db.execute(
        """
        SELECT strftime('%Y-%m', appointment_date) AS month_label, COUNT(*) AS total
        FROM appointments
        WHERE appointment_date >= date('now', '-180 days')
        GROUP BY month_label
        ORDER BY month_label ASC
        """
    ).fetchall()

    # Department-wise appointments
    dept_rows = db.execute(
        """
        SELECT dept.name, dept.color, COUNT(a.id) AS total
        FROM departments dept
        LEFT JOIN appointments a ON a.department_id = dept.id
        GROUP BY dept.id
        ORDER BY total DESC
        """
    ).fetchall()

    # Doctor-wise appointments
    doc_rows = db.execute(
        """
        SELECT d.full_name, COUNT(a.id) AS total
        FROM doctors d
        LEFT JOIN appointments a ON a.doctor_id = d.id
        WHERE d.is_active = 1
        GROUP BY d.id
        ORDER BY total DESC
        LIMIT 8
        """
    ).fetchall()

    # Status breakdown
    status_rows = db.execute(
        """
        SELECT status, COUNT(*) AS total
        FROM appointments
        GROUP BY status
        """
    ).fetchall()

    # Queue performance
    queue_perf = db.execute(
        """
        SELECT
            SUM(CASE WHEN status = 'WAITING' THEN 1 ELSE 0 END) AS waiting,
            SUM(CASE WHEN status = 'CALLED' THEN 1 ELSE 0 END) AS called,
            SUM(CASE WHEN status = 'IN CONSULTATION' THEN 1 ELSE 0 END) AS in_consultation,
            SUM(CASE WHEN status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN status = 'SKIPPED' THEN 1 ELSE 0 END) AS skipped,
            SUM(CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END) AS cancelled
        FROM queue
        """
    ).fetchone()

    return {
        "daily": {"labels": [r["appointment_date"] for r in daily_rows], "data": [r["total"] for r in daily_rows]},
        "weekly": {"labels": [r["week_label"] for r in weekly_rows], "data": [r["total"] for r in weekly_rows]},
        "monthly": {"labels": [r["month_label"] for r in monthly_rows], "data": [r["total"] for r in monthly_rows]},
        "departments": {
            "labels": [r["name"] for r in dept_rows],
            "data": [r["total"] for r in dept_rows],
            "colors": [r["color"] for r in dept_rows],
        },
        "doctors": {"labels": [r["full_name"] for r in doc_rows], "data": [r["total"] for r in doc_rows]},
        "statuses": {r["status"]: r["total"] for r in status_rows},
        "queue_performance": dict(queue_perf) if queue_perf else {},
    }
