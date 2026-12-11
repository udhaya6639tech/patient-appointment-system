import os
import sys

_DEPS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".deps")
if os.path.isdir(_DEPS_DIR) and _DEPS_DIR not in sys.path:
    sys.path.insert(0, _DEPS_DIR)
_MYSQL_DLL_DIR = r"C:\Program Files\MySQL\MySQL Workbench 8.0\swb\shell\lib\Python3.13\Lib\venv\scripts\nt"
if os.name == "nt" and os.path.isdir(_MYSQL_DLL_DIR):
    os.add_dll_directory(_MYSQL_DLL_DIR)

import secrets
from datetime import date, datetime
from functools import wraps
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    jsonify,
    abort,
)
from werkzeug.security import generate_password_hash

from config import Config
from database import get_db, close_db
from scripts.init_db import seed_database
import models


def create_app(test_config=None):
    """Application factory for MediQueue Pro."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Ensure database exists on startup
    if not os.path.exists(app.config["DATABASE_PATH"]):
        seed_database(app.config["DATABASE_PATH"])

    app.teardown_appcontext(close_db)

    # ------------------------------------------------------------------
    # Security: CSRF Protection & Context Processors
    # ------------------------------------------------------------------
    def generate_csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_hex(32)
        return session["_csrf_token"]

    @app.before_request
    def csrf_protect():
        if not app.config.get("WTF_CSRF_ENABLED", True):
            return
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            token = session.get("_csrf_token")
            submitted = (
                request.form.get("csrf_token")
                or request.headers.get("X-CSRFToken")
            )
            if not token or not submitted or not secrets.compare_digest(token, submitted):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Invalid or missing CSRF token."}), 403
                flash("Security validation failed (CSRF). Please try again.", "danger")
                return redirect(request.referrer or url_for("index"))

    @app.context_processor
    def inject_globals():
        db = get_db()
        user = None
        unread_count = 0
        role = session.get("user_role")
        uid = session.get("user_id")
        if role and uid:
            user = models.get_user_by_id(db, role, uid)
            unread_count = models.get_unread_notification_count(db, role, uid)
        return {
            "app_name": app.config["APP_NAME"],
            "hospital_name": app.config["HOSPITAL_NAME"],
            "current_user": user,
            "current_role": role,
            "unread_notifications": unread_count,
            "csrf_token": generate_csrf_token,
            "today_iso": date.today().isoformat(),
        }

    # ------------------------------------------------------------------
    # Auth Decorators
    # ------------------------------------------------------------------
    def login_required(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if not session.get("user_id") or not session.get("user_role"):
                flash("Please sign in to access that page.", "warning")
                return redirect(url_for("login", next=request.path))
            return f(*args, **kwargs)
        return decorated

    def role_required(*roles):
        def wrapper(f):
            @wraps(f)
            def decorated(*args, **kwargs):
                if not session.get("user_id") or not session.get("user_role"):
                    flash("Please sign in to continue.", "warning")
                    return redirect(url_for("login", next=request.path))
                if session.get("user_role") not in roles:
                    flash("You do not have permission to access that resource.", "danger")
                    return redirect(url_for(f"{session.get('user_role')}_dashboard"))
                return f(*args, **kwargs)
            return decorated
        return wrapper

    # ------------------------------------------------------------------
    # Public & Auth Routes
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        db = get_db()
        departments = models.get_all_departments(db)
        doctors = models.get_doctors(db)[:6]
        stats = {
            "doctors": db.execute("SELECT COUNT(*) AS c FROM doctors WHERE is_active = 1").fetchone()["c"],
            "patients": db.execute("SELECT COUNT(*) AS c FROM patients WHERE is_active = 1").fetchone()["c"],
            "departments": len(departments),
            "appointments": db.execute("SELECT COUNT(*) AS c FROM appointments").fetchone()["c"],
        }
        return render_template("index.html", departments=departments, doctors=doctors, stats=stats)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("user_id") and session.get("user_role"):
            return redirect(url_for(f"{session['user_role']}_dashboard"))

        selected_role = request.args.get("role", "patient")
        if selected_role not in ("patient", "doctor", "admin"):
            selected_role = "patient"

        if request.method == "POST":
            role = request.form.get("role", "patient")
            email = request.form.get("email", "").strip()
            password = request.form.get("password", "")

            if role not in ("patient", "doctor", "admin") or not email or not password:
                flash("Please provide a valid role, email, and password.", "danger")
                return render_template("login.html", selected_role=role)

            db = get_db()
            user = models.authenticate_user(db, role, email, password)
            if not user:
                flash("Invalid email or password for the selected role.", "danger")
                return render_template("login.html", selected_role=role)

            session.clear()
            session["user_id"] = user["id"]
            session["user_role"] = role
            session["user_name"] = user["full_name"]
            flash(f"Welcome back, {user['full_name']}!", "success")

            next_url = request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(url_for(f"{role}_dashboard"))

        return render_template("login.html", selected_role=selected_role)

    @app.route("/patient/login")
    def patient_login_alias():
        return redirect(url_for("login", role="patient"))

    @app.route("/doctor/login")
    def doctor_login_alias():
        return redirect(url_for("login", role="doctor"))

    @app.route("/admin/login")
    def admin_login_alias():
        return redirect(url_for("login", role="admin"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if session.get("user_id") and session.get("user_role"):
            return redirect(url_for(f"{session['user_role']}_dashboard"))

        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            age_raw = request.form.get("age", "").strip()
            gender = request.form.get("gender", "").strip()
            address = request.form.get("address", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not all([full_name, email, phone, age_raw, gender, password]):
                flash("All required fields must be filled out.", "danger")
                return render_template("register.html")
            if password != confirm_password:
                flash("Passwords do not match.", "danger")
                return render_template("register.html")
            if len(password) < 6:
                flash("Password must be at least 6 characters long.", "danger")
                return render_template("register.html")
            try:
                age = int(age_raw)
                if age < 1 or age > 130:
                    raise ValueError
            except ValueError:
                flash("Please enter a valid age between 1 and 130.", "danger")
                return render_template("register.html")
            if gender not in ("Male", "Female", "Other"):
                flash("Please select a valid gender.", "danger")
                return render_template("register.html")

            db = get_db()
            patient_id, err = models.register_patient(
                db, full_name, email, phone, age, gender, address, password
            )
            if err:
                flash(err, "danger")
                return render_template("register.html")

            session.clear()
            session["user_id"] = patient_id
            session["user_role"] = "patient"
            session["user_name"] = full_name
            flash("Registration successful! Welcome to PulseCare.", "success")
            return redirect(url_for("patient_dashboard"))

        return render_template("register.html")

    @app.route("/logout")
    def logout():
        session.clear()
        flash("You have been logged out securely.", "info")
        return redirect(url_for("index"))

    # ------------------------------------------------------------------
    # Patient Module
    # ------------------------------------------------------------------
    @app.route("/patient/dashboard")
    @role_required("patient")
    def patient_dashboard():
        db = get_db()
        pid = session["user_id"]
        today_str = date.today().isoformat()

        stats_row = db.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'BOOKED' AND appointment_date >= ? THEN 1 ELSE 0 END) AS upcoming,
                SUM(CASE WHEN status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed,
                SUM(CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END) AS cancelled
            FROM appointments
            WHERE patient_id = ?
            """,
            (today_str, pid),
        ).fetchone()

        recent_appts = db.execute(
            """
            SELECT a.*, d.full_name AS doctor_name, d.specialization,
                   dept.name AS department_name, q.token_display, q.status AS queue_status
            FROM appointments a
            JOIN doctors d ON a.doctor_id = d.id
            JOIN departments dept ON a.department_id = dept.id
            LEFT JOIN queue q ON q.appointment_id = a.id
            WHERE a.patient_id = ?
            ORDER BY a.appointment_date DESC, a.time_slot DESC
            LIMIT 8
            """,
            (pid,),
        ).fetchall()

        queue_info = models.get_patient_queue_position(db, pid, today_str)
        notifications = models.get_notifications(db, "patient", pid, limit=6)

        return render_template(
            "patient_dashboard.html",
            stats=dict(stats_row),
            recent_appointments=recent_appts,
            queue_info=queue_info,
            notifications=notifications,
        )

    # ------------------------------------------------------------------
    # Doctor Directory & Profiles
    # ------------------------------------------------------------------
    @app.route("/doctors")
    def doctors_list():
        db = get_db()
        search_q = request.args.get("q", "").strip()
        dept_id = request.args.get("department_id", "").strip()
        departments = models.get_all_departments(db)
        doctors = models.get_doctors(db, search_query=search_q, department_id=dept_id or None)
        return render_template(
            "doctors.html",
            doctors=doctors,
            departments=departments,
            search_query=search_q,
            selected_dept=dept_id,
        )

    @app.route("/doctors/<int:doctor_id>")
    def doctor_details(doctor_id):
        db = get_db()
        doctor = models.get_user_by_id(db, "doctor", doctor_id)
        if not doctor or not doctor["is_active"]:
            abort(404)
        availability = models.get_doctor_availability(db, doctor_id)
        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        return render_template(
            "doctor_details.html",
            doctor=doctor,
            availability=availability,
            day_names=day_names,
        )

    # ------------------------------------------------------------------
    # Appointment Booking & Management
    # ------------------------------------------------------------------
    @app.route("/book-appointment", methods=["GET", "POST"])
    @role_required("patient")
    def book_appointment():
        db = get_db()
        departments = models.get_all_departments(db)
        doctors = models.get_doctors(db)
        preselected_doctor_id = request.args.get("doctor_id", "")

        if request.method == "POST":
            doctor_id = request.form.get("doctor_id", "").strip()
            appointment_date = request.form.get("appointment_date", "").strip()
            time_slot = request.form.get("time_slot", "").strip()
            reason = request.form.get("reason", "").strip()

            if not doctor_id or not appointment_date or not time_slot:
                flash("Please select a doctor, appointment date, and time slot.", "danger")
                return render_template(
                    "book_appointment.html",
                    departments=departments,
                    doctors=doctors,
                    preselected_doctor_id=doctor_id,
                )

            appt, err = models.book_appointment(
                db, session["user_id"], int(doctor_id), appointment_date, time_slot, reason
            )
            if err:
                flash(err, "danger")
                return render_template(
                    "book_appointment.html",
                    departments=departments,
                    doctors=doctors,
                    preselected_doctor_id=doctor_id,
                )

            flash(f"Appointment booked! Your token is {appt['token_display']}.", "success")
            return redirect(url_for("appointment_confirmation", appointment_id=appt["id"]))

        return render_template(
            "book_appointment.html",
            departments=departments,
            doctors=doctors,
            preselected_doctor_id=preselected_doctor_id,
        )

    @app.route("/appointments/<int:appointment_id>/confirmation")
    @login_required
    def appointment_confirmation(appointment_id):
        db = get_db()
        appt = db.execute(
            """
            SELECT a.*, p.full_name AS patient_name, p.phone AS patient_phone,
                   d.full_name AS doctor_name, d.specialization, d.consultation_fee,
                   dept.name AS department_name, q.token_display, q.token_number, q.status AS queue_status
            FROM appointments a
            JOIN patients p ON a.patient_id = p.id
            JOIN doctors d ON a.doctor_id = d.id
            JOIN departments dept ON a.department_id = dept.id
            LEFT JOIN queue q ON q.appointment_id = a.id
            WHERE a.id = ?
            """,
            (appointment_id,),
        ).fetchone()
        if not appt:
            abort(404)
        role = session["user_role"]
        uid = session["user_id"]
        if role == "patient" and appt["patient_id"] != uid:
            abort(403)
        if role == "doctor" and appt["doctor_id"] != uid:
            abort(403)
        return render_template("appointment_confirmation.html", appt=appt)

    @app.route("/appointments")
    @login_required
    def appointments_list():
        db = get_db()
        role = session["user_role"]
        uid = session["user_id"]
        status_filter = request.args.get("status", "").strip()
        date_filter = request.args.get("date", "").strip()

        sql = """
            SELECT a.*, p.full_name AS patient_name, p.phone AS patient_phone,
                   d.full_name AS doctor_name, d.specialization,
                   dept.name AS department_name, q.token_display, q.status AS queue_status
            FROM appointments a
            JOIN patients p ON a.patient_id = p.id
            JOIN doctors d ON a.doctor_id = d.id
            JOIN departments dept ON a.department_id = dept.id
            LEFT JOIN queue q ON q.appointment_id = a.id
            WHERE 1=1
        """
        params = []
        if role == "patient":
            sql += " AND a.patient_id = ?"
            params.append(uid)
        elif role == "doctor":
            sql += " AND a.doctor_id = ?"
            params.append(uid)

        if status_filter:
            sql += " AND a.status = ?"
            params.append(status_filter)
        if date_filter:
            sql += " AND a.appointment_date = ?"
            params.append(date_filter)

        sql += " ORDER BY a.appointment_date DESC, a.time_slot DESC"
        rows = db.execute(sql, params).fetchall()
        return render_template(
            "appointments.html",
            appointments=rows,
            status_filter=status_filter,
            date_filter=date_filter,
        )

    @app.route("/appointments/<int:appointment_id>/cancel", methods=["POST"])
    @login_required
    def cancel_appointment_route(appointment_id):
        db = get_db()
        ok, msg = models.cancel_appointment(
            db, appointment_id, session["user_role"], session["user_id"]
        )
        flash(msg, "success" if ok else "danger")
        return redirect(request.referrer or url_for("appointments_list"))

    # ------------------------------------------------------------------
    # Doctor Module
    # ------------------------------------------------------------------
    @app.route("/doctor/dashboard")
    @role_required("doctor")
    def doctor_dashboard():
        db = get_db()
        did = session["user_id"]
        today_str = date.today().isoformat()

        queue_summary = models.get_doctor_queue_summary(db, did, today_str)
        total_patients = db.execute(
            "SELECT COUNT(DISTINCT patient_id) AS c FROM appointments WHERE doctor_id = ?",
            (did,),
        ).fetchone()["c"]
        today_appts_count = db.execute(
            "SELECT COUNT(*) AS c FROM appointments WHERE doctor_id = ? AND appointment_date = ? AND status != 'CANCELLED'",
            (did, today_str),
        ).fetchone()["c"]

        availability = models.get_doctor_availability(db, did)
        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

        return render_template(
            "doctor_dashboard.html",
            queue_summary=queue_summary,
            total_patients=total_patients,
            today_appts_count=today_appts_count,
            availability=availability,
            day_names=day_names,
        )

    @app.route("/doctor/queue/call-next", methods=["POST"])
    @role_required("doctor")
    def doctor_call_next_route():
        db = get_db()
        q_date = request.form.get("queue_date") or date.today().isoformat()
        called, err = models.doctor_call_next(db, session["user_id"], q_date)
        if err:
            flash(err, "warning")
        else:
            flash(f"Called Token {called['token_display']}!", "success")
        return redirect(request.referrer or url_for("doctor_dashboard"))

    @app.route("/doctor/queue/<int:queue_id>/<action>", methods=["POST"])
    @role_required("doctor")
    def doctor_queue_action(queue_id, action):
        db = get_db()
        ok, msg = models.doctor_update_queue_status(db, session["user_id"], queue_id, action)
        flash(msg, "success" if ok else "danger")
        return redirect(request.referrer or url_for("doctor_dashboard"))

    @app.route("/doctor/availability", methods=["POST"])
    @role_required("doctor")
    def doctor_update_availability():
        db = get_db()
        did = session["user_id"]
        day_of_week = int(request.form.get("day_of_week", 0))
        start_time = request.form.get("start_time", "09:00")
        end_time = request.form.get("end_time", "17:00")
        slot_duration = int(request.form.get("slot_duration_minutes", 15))
        is_available = 1 if request.form.get("is_available") == "1" else 0

        if start_time >= end_time:
            flash("Start time must be earlier than end time.", "danger")
            return redirect(url_for("doctor_dashboard"))

        db.execute(
            """
            INSERT INTO doctor_availability (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_available)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(doctor_id, day_of_week) DO UPDATE SET
                start_time = excluded.start_time,
                end_time = excluded.end_time,
                slot_duration_minutes = excluded.slot_duration_minutes,
                is_available = excluded.is_available
            """,
            (did, day_of_week, start_time, end_time, slot_duration, is_available),
        )
        db.commit()
        flash("Availability schedule updated.", "success")
        return redirect(url_for("doctor_dashboard"))

    # ------------------------------------------------------------------
    # Live Queue Page
    # ------------------------------------------------------------------
    @app.route("/queue")
    @login_required
    def queue_view():
        db = get_db()
        role = session["user_role"]
        uid = session["user_id"]
        today_str = date.today().isoformat()
        selected_date = request.args.get("date", today_str)

        doctors = models.get_doctors(db)
        if role == "doctor":
            selected_doctor_id = uid
        else:
            doc_param = request.args.get("doctor_id")
            if doc_param and doc_param.isdigit():
                selected_doctor_id = int(doc_param)
            elif doctors:
                selected_doctor_id = doctors[0]["id"]
            else:
                selected_doctor_id = None

        queue_summary = (
            models.get_doctor_queue_summary(db, selected_doctor_id, selected_date)
            if selected_doctor_id
            else None
        )
        patient_queue = (
            models.get_patient_queue_position(db, uid, today_str)
            if role == "patient"
            else None
        )
        return render_template(
            "queue.html",
            doctors=doctors,
            selected_doctor_id=selected_doctor_id,
            selected_date=selected_date,
            queue_summary=queue_summary,
            patient_queue=patient_queue,
        )

    # ------------------------------------------------------------------
    # Admin Module
    # ------------------------------------------------------------------
    @app.route("/admin/dashboard")
    @role_required("admin")
    def admin_dashboard():
        db = get_db()
        today_str = date.today().isoformat()

        stats = {
            "total_patients": db.execute("SELECT COUNT(*) AS c FROM patients").fetchone()["c"],
            "total_doctors": db.execute("SELECT COUNT(*) AS c FROM doctors WHERE is_active = 1").fetchone()["c"],
            "total_appointments": db.execute("SELECT COUNT(*) AS c FROM appointments").fetchone()["c"],
            "today_appointments": db.execute(
                "SELECT COUNT(*) AS c FROM appointments WHERE appointment_date = ?", (today_str,)
            ).fetchone()["c"],
            "waiting_patients": db.execute(
                "SELECT COUNT(*) AS c FROM queue WHERE queue_date = ? AND status IN ('WAITING', 'CALLED')",
                (today_str,),
            ).fetchone()["c"],
            "completed_consultations": db.execute(
                "SELECT COUNT(*) AS c FROM appointments WHERE status = 'COMPLETED'"
            ).fetchone()["c"],
            "cancelled_appointments": db.execute(
                "SELECT COUNT(*) AS c FROM appointments WHERE status = 'CANCELLED'"
            ).fetchone()["c"],
        }

        departments = models.get_all_departments(db)
        doctors = models.get_doctors(db, include_inactive=True)
        patient_search = request.args.get("patient_q", "").strip()
        if patient_search:
            like = f"%{patient_search}%"
            patients = db.execute(
                "SELECT * FROM patients WHERE full_name LIKE ? OR email LIKE ? OR phone LIKE ? ORDER BY created_at DESC",
                (like, like, like),
            ).fetchall()
        else:
            patients = db.execute("SELECT * FROM patients ORDER BY created_at DESC LIMIT 20").fetchall()

        recent_appointments = db.execute(
            """
            SELECT a.*, p.full_name AS patient_name, d.full_name AS doctor_name,
                   dept.name AS department_name, q.token_display, q.status AS queue_status
            FROM appointments a
            JOIN patients p ON a.patient_id = p.id
            JOIN doctors d ON a.doctor_id = d.id
            JOIN departments dept ON a.department_id = dept.id
            LEFT JOIN queue q ON q.appointment_id = a.id
            ORDER BY a.appointment_date DESC, a.time_slot DESC
            LIMIT 15
            """
        ).fetchall()

        today_queues = db.execute(
            """
            SELECT d.id AS doctor_id, d.full_name AS doctor_name, dept.name AS department_name,
                   SUM(CASE WHEN q.status = 'WAITING' THEN 1 ELSE 0 END) AS waiting,
                   SUM(CASE WHEN q.status IN ('CALLED', 'IN CONSULTATION') THEN 1 ELSE 0 END) AS active,
                   SUM(CASE WHEN q.status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed
            FROM doctors d
            JOIN departments dept ON d.department_id = dept.id
            LEFT JOIN queue q ON q.doctor_id = d.id AND q.queue_date = ?
            WHERE d.is_active = 1
            GROUP BY d.id
            ORDER BY d.full_name ASC
            """,
            (today_str,),
        ).fetchall()

        return render_template(
            "admin_dashboard.html",
            stats=stats,
            departments=departments,
            doctors=doctors,
            patients=patients,
            patient_search=patient_search,
            recent_appointments=recent_appointments,
            today_queues=today_queues,
        )

    @app.route("/admin/doctors/add", methods=["POST"])
    @role_required("admin")
    def admin_add_doctor():
        db = get_db()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        department_id = request.form.get("department_id", "")
        specialization = request.form.get("specialization", "").strip()
        qualification = request.form.get("qualification", "MBBS, MD").strip()
        experience_years = int(request.form.get("experience_years", 5) or 5)
        consultation_fee = float(request.form.get("consultation_fee", 500) or 500)
        avg_mins = int(request.form.get("avg_consultation_minutes", 15) or 15)
        bio = request.form.get("bio", "").strip()
        password = request.form.get("password", "Doctor@123")

        if not all([full_name, email, phone, department_id, specialization]):
            flash("Please fill in all required doctor fields.", "danger")
            return redirect(url_for("admin_dashboard"))

        if db.execute("SELECT id FROM doctors WHERE lower(email) = lower(?)", (email,)).fetchone():
            flash("A doctor with this email already exists.", "danger")
            return redirect(url_for("admin_dashboard"))

        colors = ["#2563EB", "#7C3AED", "#06B6D4", "#0D9488", "#10B981", "#EC4899", "#F59E0B"]
        avatar_color = colors[len(full_name) % len(colors)]

        cur = db.execute(
            """
            INSERT INTO doctors (
                full_name, email, phone, department_id, specialization,
                qualification, experience_years, consultation_fee,
                avg_consultation_minutes, bio, avatar_color, password_hash
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                full_name, email, phone, int(department_id), specialization,
                qualification, experience_years, consultation_fee,
                avg_mins, bio, avatar_color, generate_password_hash(password, method="pbkdf2:sha256"),
            ),
        )
        new_doc_id = cur.lastrowid
        # Default Mon-Sat availability
        for day_idx in range(6):
            db.execute(
                """
                INSERT INTO doctor_availability (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_available)
                VALUES (?, ?, '09:00', '17:00', ?, 1)
                """,
                (new_doc_id, day_idx, avg_mins),
            )
        db.commit()
        flash(f"{full_name} added successfully!", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/doctors/<int:doctor_id>/edit", methods=["POST"])
    @role_required("admin")
    def admin_edit_doctor(doctor_id):
        db = get_db()
        full_name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        department_id = int(request.form.get("department_id"))
        specialization = request.form.get("specialization", "").strip()
        qualification = request.form.get("qualification", "").strip()
        experience_years = int(request.form.get("experience_years", 0))
        consultation_fee = float(request.form.get("consultation_fee", 500))
        avg_mins = int(request.form.get("avg_consultation_minutes", 15))
        is_active = 1 if request.form.get("is_active", "1") == "1" else 0

        db.execute(
            """
            UPDATE doctors
            SET full_name = ?, phone = ?, department_id = ?, specialization = ?,
                qualification = ?, experience_years = ?, consultation_fee = ?,
                avg_consultation_minutes = ?, is_active = ?
            WHERE id = ?
            """,
            (
                full_name, phone, department_id, specialization,
                qualification, experience_years, consultation_fee,
                avg_mins, is_active, doctor_id,
            ),
        )
        db.commit()
        flash("Doctor details updated.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/doctors/<int:doctor_id>/delete", methods=["POST"])
    @role_required("admin")
    def admin_delete_doctor(doctor_id):
        db = get_db()
        active_appts = db.execute(
            """
            SELECT COUNT(*) AS c FROM appointments
            WHERE doctor_id = ? AND status IN ('BOOKED', 'IN CONSULTATION')
            """,
            (doctor_id,),
        ).fetchone()["c"]
        if active_appts > 0:
            # Safe soft-delete / deactivation if active appointments exist
            db.execute("UPDATE doctors SET is_active = 0 WHERE id = ?", (doctor_id,))
            db.commit()
            flash("Doctor has active appointments and was safely deactivated instead of deleted.", "warning")
            return redirect(url_for("admin_dashboard"))

        db.execute("DELETE FROM doctors WHERE id = ?", (doctor_id,))
        db.commit()
        flash("Doctor removed safely.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/departments/add", methods=["POST"])
    @role_required("admin")
    def admin_add_department():
        db = get_db()
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        color = request.form.get("color", "#2563EB").strip()
        icon = request.form.get("icon", "stethoscope").strip()
        if not name:
            flash("Department name is required.", "danger")
            return redirect(url_for("admin_dashboard"))
        if db.execute("SELECT id FROM departments WHERE lower(name) = lower(?)", (name,)).fetchone():
            flash("Department already exists.", "warning")
            return redirect(url_for("admin_dashboard"))
        db.execute(
            "INSERT INTO departments (name, description, icon, color) VALUES (?, ?, ?, ?)",
            (name, description, icon, color),
        )
        db.commit()
        flash(f"Department '{name}' added.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/departments/<int:dept_id>/delete", methods=["POST"])
    @role_required("admin")
    def admin_delete_department(dept_id):
        db = get_db()
        doc_cnt = db.execute("SELECT COUNT(*) AS c FROM doctors WHERE department_id = ?", (dept_id,)).fetchone()["c"]
        if doc_cnt > 0:
            flash("Cannot delete department with assigned doctors. Reassign or remove doctors first.", "danger")
            return redirect(url_for("admin_dashboard"))
        db.execute("DELETE FROM departments WHERE id = ?", (dept_id,))
        db.commit()
        flash("Department deleted.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/users/patient/<int:patient_id>/toggle", methods=["POST"])
    @role_required("admin")
    def admin_toggle_patient(patient_id):
        db = get_db()
        row = db.execute("SELECT is_active FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if row:
            new_state = 0 if row["is_active"] else 1
            db.execute("UPDATE patients SET is_active = ? WHERE id = ?", (new_state, patient_id))
            db.commit()
            flash("Patient account status updated.", "success")
        return redirect(url_for("admin_dashboard"))

    # ------------------------------------------------------------------
    # Profile, Notifications, Reports
    # ------------------------------------------------------------------
    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        db = get_db()
        role = session["user_role"]
        uid = session["user_id"]

        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            new_password = request.form.get("new_password", "")
            if role == "patient":
                phone = request.form.get("phone", "").strip()
                age = int(request.form.get("age", 25))
                gender = request.form.get("gender", "Other")
                address = request.form.get("address", "").strip()
                db.execute(
                    "UPDATE patients SET full_name = ?, phone = ?, age = ?, gender = ?, address = ? WHERE id = ?",
                    (full_name, phone, age, gender, address, uid),
                )
                if new_password:
                    db.execute("UPDATE patients SET password_hash = ? WHERE id = ?", (generate_password_hash(new_password, method="pbkdf2:sha256"), uid))
            elif role == "doctor":
                phone = request.form.get("phone", "").strip()
                bio = request.form.get("bio", "").strip()
                db.execute("UPDATE doctors SET full_name = ?, phone = ?, bio = ? WHERE id = ?", (full_name, phone, bio, uid))
                if new_password:
                    db.execute("UPDATE doctors SET password_hash = ? WHERE id = ?", (generate_password_hash(new_password, method="pbkdf2:sha256"), uid))
            elif role == "admin":
                db.execute("UPDATE admins SET full_name = ? WHERE id = ?", (full_name, uid))
                if new_password:
                    db.execute("UPDATE admins SET password_hash = ? WHERE id = ?", (generate_password_hash(new_password, method="pbkdf2:sha256"), uid))

            session["user_name"] = full_name
            db.commit()
            flash("Profile updated successfully.", "success")
            return redirect(url_for("profile"))

        user = models.get_user_by_id(db, role, uid)
        return render_template("profile.html", user=user)

    @app.route("/notifications")
    @login_required
    def notifications_page():
        db = get_db()
        notifs = models.get_notifications(db, session["user_role"], session["user_id"], limit=50)
        return render_template("notifications.html", notifications=notifs)

    @app.route("/notifications/mark-read", methods=["POST"])
    @login_required
    def mark_notifications_read_route():
        db = get_db()
        notif_id = request.form.get("notif_id")
        models.mark_notifications_read(
            db, session["user_role"], session["user_id"], int(notif_id) if notif_id else None
        )
        flash("Notifications marked as read.", "success")
        return redirect(request.referrer or url_for("notifications_page"))

    @app.route("/reports")
    @role_required("admin", "doctor")
    def reports_page():
        db = get_db()
        report_data = models.get_reports_data(db)
        return render_template("reports.html", report_data=report_data)

    # ------------------------------------------------------------------
    # JSON APIs (Slots, Doctors, Live Queue Polling, Reports)
    # ------------------------------------------------------------------
    @app.route("/api/doctors")
    def api_doctors():
        db = get_db()
        dept_id = request.args.get("department_id")
        docs = models.get_doctors(db, department_id=dept_id or None)
        return jsonify([
            {
                "id": d["id"],
                "full_name": d["full_name"],
                "specialization": d["specialization"],
                "department_id": d["department_id"],
                "department_name": d["department_name"],
                "consultation_fee": d["consultation_fee"],
                "avg_consultation_minutes": d["avg_consultation_minutes"],
            }
            for d in docs
        ])

    @app.route("/api/slots")
    def api_slots():
        doctor_id = request.args.get("doctor_id")
        date_str = request.args.get("date")
        if not doctor_id or not date_str:
            return jsonify({"slots": [], "error": "doctor_id and date are required."}), 400
        db = get_db()
        slots, err = models.generate_available_slots(db, int(doctor_id), date_str)
        return jsonify({"slots": slots, "error": err})

    @app.route("/api/queue/status")
    @login_required
    def api_queue_status():
        db = get_db()
        doctor_id = request.args.get("doctor_id")
        q_date = request.args.get("date") or date.today().isoformat()
        if session["user_role"] == "doctor":
            doctor_id = session["user_id"]
        if not doctor_id:
            return jsonify({"error": "doctor_id is required."}), 400
        summary = models.get_doctor_queue_summary(db, int(doctor_id), q_date)
        patient_pos = (
            models.get_patient_queue_position(db, session["user_id"], q_date)
            if session["user_role"] == "patient"
            else None
        )
        return jsonify({"summary": summary, "patient_position": patient_pos})

    @app.route("/api/reports/data")
    @role_required("admin", "doctor")
    def api_reports_data():
        db = get_db()
        return jsonify(models.get_reports_data(db))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
