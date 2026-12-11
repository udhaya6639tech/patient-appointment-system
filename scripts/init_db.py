import os
import sys
from datetime import date, timedelta

# Allow running directly as `python scripts/init_db.py`
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_DEPS_DIR = os.path.join(ROOT_DIR, ".deps")
if os.path.isdir(_DEPS_DIR) and _DEPS_DIR not in sys.path:
    sys.path.insert(0, _DEPS_DIR)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
_MYSQL_DLL_DIR = r"C:\Program Files\MySQL\MySQL Workbench 8.0\swb\shell\lib\Python3.13\Lib\venv\scripts\nt"
if os.name == "nt" and os.path.isdir(_MYSQL_DLL_DIR):
    os.add_dll_directory(_MYSQL_DLL_DIR)

from werkzeug.security import generate_password_hash

from config import Config
from database import init_schema, get_db_connection


def seed_database(db_path=None, reset=False):
    """Initialize schema and seed initial admin, departments, doctors, availability, and sample records."""
    target_db = db_path or Config.DATABASE_PATH
    if reset and os.path.exists(target_db):
        os.remove(target_db)

    init_schema(target_db)
    conn = get_db_connection(target_db)

    try:
        # 1. Seed initial Admin
        admin_email = os.environ.get("ADMIN_EMAIL", "admin@pulsecare.com")
        admin_password = os.environ.get("ADMIN_PASSWORD", "Admin@123")
        existing_admin = conn.execute("SELECT id FROM admins WHERE email = ?", (admin_email,)).fetchone()
        if not existing_admin:
            conn.execute(
                """
                INSERT INTO admins (full_name, email, password_hash, role_title)
                VALUES (?, ?, ?, ?)
                """,
                ("Dr. Vikram Rao", admin_email, generate_password_hash(admin_password, method="pbkdf2:sha256"), "Chief Medical Administrator"),
            )

        # 2. Seed Departments
        departments_data = [
            ("Cardiology", "Heart, vascular care, ECG, and cardiac rehabilitation.", "heart-pulse", "#EC4899"),
            ("Neurology", "Brain, spine, nerve disorders, and migraine clinic.", "brain", "#7C3AED"),
            ("Orthopedics", "Bone, joint, sports injury, and physiotherapy care.", "bone", "#F59E0B"),
            ("Pediatrics", "Comprehensive child, infant, and adolescent healthcare.", "baby", "#06B6D4"),
            ("Dermatology", "Skin, hair, allergy, and clinical dermatology.", "sparkles", "#10B981"),
            ("General Medicine", "Primary care, preventive health, and chronic disease management.", "stethoscope", "#2563EB"),
        ]
        for name, desc, icon, color in departments_data:
            conn.execute(
                """
                INSERT OR IGNORE INTO departments (name, description, icon, color)
                VALUES (?, ?, ?, ?)
                """,
                (name, desc, icon, color),
            )

        dept_map = {
            row["name"]: row["id"]
            for row in conn.execute("SELECT id, name FROM departments").fetchall()
        }

        # 3. Seed Doctors (if none exist)
        doc_count = conn.execute("SELECT COUNT(*) AS c FROM doctors").fetchone()["c"]
        if doc_count == 0:
            doctors_data = [
                (
                    "Dr. Aarav Sharma",
                    "aarav.sharma@pulsecare.com",
                    "+91 98765 11001",
                    dept_map["Cardiology"],
                    "Senior Interventional Cardiologist",
                    "MBBS, MD, DM (Cardiology)",
                    12,
                    800.0,
                    15,
                    "Specializes in preventive cardiology, hypertension, and echocardiographic diagnostics.",
                    "#EC4899",
                ),
                (
                    "Dr. Priya Nair",
                    "priya.nair@pulsecare.com",
                    "+91 98765 11002",
                    dept_map["Neurology"],
                    "Consultant Neurologist",
                    "MBBS, MD, DM (Neurology)",
                    9,
                    750.0,
                    20,
                    "Focuses on migraine management, epilepsy care, and neuro-rehabilitation.",
                    "#7C3AED",
                ),
                (
                    "Dr. Rohan Deshmukh",
                    "rohan.deshmukh@pulsecare.com",
                    "+91 98765 11003",
                    dept_map["Orthopedics"],
                    "Orthopedic & Joint Surgeon",
                    "MBBS, MS (Orthopedics)",
                    11,
                    700.0,
                    15,
                    "Expert in sports injuries, arthroscopy, and joint replacement recovery.",
                    "#F59E0B",
                ),
                (
                    "Dr. Meera Iyer",
                    "meera.iyer@pulsecare.com",
                    "+91 98765 11004",
                    dept_map["Pediatrics"],
                    "Senior Pediatrician",
                    "MBBS, MD (Pediatrics)",
                    10,
                    600.0,
                    15,
                    "Dedicated to child nutrition, immunization, and developmental pediatrics.",
                    "#06B6D4",
                ),
                (
                    "Dr. Kabir Malhotra",
                    "kabir.malhotra@pulsecare.com",
                    "+91 98765 11005",
                    dept_map["Dermatology"],
                    "Clinical Dermatologist",
                    "MBBS, MD (Dermatology)",
                    7,
                    650.0,
                    15,
                    "Treats eczema, acne, hair disorders, and allergic skin conditions.",
                    "#10B981",
                ),
                (
                    "Dr. Ananya Kulkarni",
                    "ananya.kulkarni@pulsecare.com",
                    "+91 98765 11006",
                    dept_map["General Medicine"],
                    "Internal Medicine Specialist",
                    "MBBS, MD (General Medicine)",
                    8,
                    500.0,
                    15,
                    "Provides holistic primary care, diabetes management, and fever clinics.",
                    "#2563EB",
                ),
            ]
            doc_pw_hash = generate_password_hash("Doctor@123", method="pbkdf2:sha256")
            for doc in doctors_data:
                cur = conn.execute(
                    """
                    INSERT INTO doctors (
                        full_name, email, phone, department_id, specialization,
                        qualification, experience_years, consultation_fee,
                        avg_consultation_minutes, bio, avatar_color, password_hash
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*doc, doc_pw_hash),
                )
                doctor_id = cur.lastrowid
                # Seed Mon-Sat availability (0..5) + Sun (6) available for demo convenience
                for day_idx in range(7):
                    start_t = "09:00" if day_idx < 6 else "10:00"
                    end_t = "17:00" if day_idx < 6 else "14:00"
                    conn.execute(
                        """
                        INSERT INTO doctor_availability (doctor_id, day_of_week, start_time, end_time, slot_duration_minutes, is_available)
                        VALUES (?, ?, ?, ?, ?, 1)
                        """,
                        (doctor_id, day_idx, start_t, end_t, doc[8]),
                    )

        # 4. Seed Sample Patients
        pat_count = conn.execute("SELECT COUNT(*) AS c FROM patients").fetchone()["c"]
        if pat_count == 0:
            pat_pw_hash = generate_password_hash("Patient@123", method="pbkdf2:sha256")
            patients_data = [
                ("Aisha Verma", "aisha.verma@example.com", "+91 98111 22001", 28, "Female", "14 MG Road, Bengaluru", pat_pw_hash),
                ("Siddharth Patel", "siddharth.patel@example.com", "+91 98111 22002", 34, "Male", "22 Satellite Road, Ahmedabad", pat_pw_hash),
                ("Neha Joshi", "neha.joshi@example.com", "+91 98111 22003", 42, "Female", "8FC Road, Pune", pat_pw_hash),
                ("Arjun Reddy", "arjun.reddy@example.com", "+91 98111 22004", 31, "Male", "45 Jubilee Hills, Hyderabad", pat_pw_hash),
            ]
            for pat in patients_data:
                conn.execute(
                    """
                    INSERT INTO patients (full_name, email, phone, age, gender, address, password_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    pat,
                )

        # 5. Seed Sample Appointments & Queue if empty
        appt_count = conn.execute("SELECT COUNT(*) AS c FROM appointments").fetchone()["c"]
        if appt_count == 0:
            today = date.today()
            yesterday = today - timedelta(days=1)
            two_days_ago = today - timedelta(days=2)
            tomorrow = today + timedelta(days=1)

            doctors = conn.execute("SELECT id, department_id FROM doctors ORDER BY id ASC").fetchall()
            patients = conn.execute("SELECT id FROM patients ORDER BY id ASC").fetchall()

            sample_appts = [
                # Past completed & cancelled for analytics
                ("APT-SEED-0001", patients[0]["id"], doctors[0]["id"], doctors[0]["department_id"], two_days_ago.isoformat(), "09:30", "Routine cardiac checkup", "COMPLETED", 1, "COMPLETED"),
                ("APT-SEED-0002", patients[1]["id"], doctors[1]["id"], doctors[1]["department_id"], two_days_ago.isoformat(), "10:00", "Frequent headaches", "COMPLETED", 1, "COMPLETED"),
                ("APT-SEED-0003", patients[2]["id"], doctors[2]["id"], doctors[2]["department_id"], yesterday.isoformat(), "11:00", "Knee pain follow-up", "COMPLETED", 1, "COMPLETED"),
                ("APT-SEED-0004", patients[3]["id"], doctors[3]["id"], doctors[3]["department_id"], yesterday.isoformat(), "14:00", "Pediatric fever check", "CANCELLED", 1, "CANCELLED"),
                # Today's active queue for Doctor 1 (Dr. Aarav Sharma)
                ("APT-SEED-0005", patients[1]["id"], doctors[0]["id"], doctors[0]["department_id"], today.isoformat(), "09:00", "Blood pressure review", "COMPLETED", 1, "COMPLETED"),
                ("APT-SEED-0006", patients[2]["id"], doctors[0]["id"], doctors[0]["department_id"], today.isoformat(), "09:30", "Chest discomfort evaluation", "IN CONSULTATION", 2, "IN CONSULTATION"),
                ("APT-SEED-0007", patients[0]["id"], doctors[0]["id"], doctors[0]["department_id"], today.isoformat(), "10:00", "ECG & lipid profile review", "BOOKED", 3, "WAITING"),
                ("APT-SEED-0008", patients[3]["id"], doctors[0]["id"], doctors[0]["department_id"], today.isoformat(), "10:30", "Annual heart screening", "BOOKED", 4, "WAITING"),
                # Upcoming tomorrow
                ("APT-SEED-0009", patients[0]["id"], doctors[5]["id"], doctors[5]["department_id"], tomorrow.isoformat(), "11:00", "General wellness consultation", "BOOKED", 1, "WAITING"),
            ]

            for code, pid, did, dept_id, adate, slot, reason, astatus, tok_num, qstatus in sample_appts:
                cur = conn.execute(
                    """
                    INSERT INTO appointments (appointment_code, patient_id, doctor_id, department_id, appointment_date, time_slot, reason, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (code, pid, did, dept_id, adate, slot, reason, astatus),
                )
                appt_id = cur.lastrowid
                tok_display = f"D{did:02d}-{tok_num:03d}"
                conn.execute(
                    """
                    INSERT INTO queue (appointment_id, doctor_id, patient_id, queue_date, token_number, token_display, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (appt_id, did, pid, adate, tok_num, tok_display, qstatus),
                )

            # Seed sample notifications for Aisha Verma (patient 1)
            conn.execute(
                """
                INSERT INTO notifications (user_role, user_id, title, message, notif_type)
                VALUES
                ('patient', ?, 'Appointment Confirmed & Token Generated', 'Your appointment with Dr. Aarav Sharma today at 10:00 has token D01-003.', 'success'),
                ('patient', ?, 'Upcoming Reminder', 'You have an upcoming appointment tomorrow at 11:00 with Dr. Ananya Kulkarni.', 'info')
                """,
                (patients[0]["id"], patients[0]["id"]),
            )

        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    seed_database()
    print(f"Database initialized successfully at: {Config.DATABASE_PATH}")
    print("Default Admin Login  -> admin@pulsecare.com / Admin@123")
    print("Sample Doctor Login  -> aarav.sharma@pulsecare.com / Doctor@123")
    print("Sample Patient Login -> aisha.verma@example.com / Patient@123")
