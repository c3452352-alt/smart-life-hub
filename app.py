
from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
import os
import json
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from werkzeug.security import generate_password_hash, check_password_hash
from models import (
    db, User, StudyFile, AccessRequest, FilePermission,
    GlobalFilePermission, Quiz, QuizAttempt,
    ActivityLog, WebsiteUsage
)
from sqlalchemy import func
from flask_wtf.csrf import CSRFProtect
from werkzeug.utils import secure_filename
from flask import send_file, abort
import uuid
from datetime import datetime
from google import genai
from pypdf import PdfReader

load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

ai_client = genai.Client(
    api_key=GEMINI_API_KEY
) if GEMINI_API_KEY else None
BASE_DIR=os.path.abspath(os.path.dirname(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static")
)
import os

app.config["UPLOAD_FOLDER"] = os.path.join(
    app.instance_path,
    "private_uploads"
)

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
UPLOAD_FOLDER = os.path.join(app.instance_path, "private_uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-only-change-this")
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
    "DATABASE_URL", "sqlite:///smartlife.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
csrf = CSRFProtect(app)
db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))
DATA_FOLDER = "data"
os.makedirs(DATA_FOLDER, exist_ok=True)


# -------------------- DATA MANAGEMENT --------------------

def data_path(filename):
    return os.path.join(DATA_FOLDER, filename)


def load_data(filename):
    path = data_path(filename)

    # Preserve and load the old daily_planner.json if needed
    if filename == "daily_planner.json" and not os.path.exists(path):
        old_path = "daily_planner.json"
        if os.path.exists(old_path):
            path = old_path

    if not os.path.exists(path):
        return []

    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_data(filename, data):
    path = data_path(filename)

    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)


def next_id(items):
    return max(
        [item.get("id", 0) for item in items if isinstance(item.get("id"), int)],
        default=0
    ) + 1


def get_json():
    return request.get_json(silent=True) or {}
# ---------------- ACTIVITY LOGGER ----------------

def log_activity(user_id, action, details=""):
    activity = ActivityLog(
        user_id=user_id,
        action=action,
        details=details
    )

    db.session.add(activity)
    db.session.commit()


# -------------------- PAGE ROUTES --------------------

from flask import redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or len(password) < 8:
            flash("Fill all fields. Password must be at least 8 characters.")
            return redirect(url_for("register"))

        if User.query.filter_by(username=username).first():
            flash("Username already exists.")
            return redirect(url_for("register"))

        if User.query.filter_by(email=email).first():
            flash("Email already registered.")
            return redirect(url_for("register"))

        student = User(
            username=username,
            email=email,
            password_hash=generate_password_hash(password),
            role="student"
        )

        db.session.add(student)
        db.session.commit()
        login_user(student)
        return redirect(url_for("home"))

    return render_template("register.html")




@app.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        if (current_user.role or "").strip().lower() == "admin":
            return redirect(url_for("admin_dashboard"))

        return redirect(url_for("student_dashboard"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter email and password.", "error")
            return render_template("login.html")

        user = User.query.filter(
            func.lower(User.email) == email
        ).first()

        if user:
            try:
                password_valid = check_password_hash(
                    user.password_hash,
                    password
                )
            except (ValueError, TypeError):
                password_valid = False

            if password_valid:
                login_user(user)

                if (user.role or "").strip().lower() == "admin":
                    flash("Admin login successful!", "success")
                    return redirect(url_for("admin_dashboard"))

                flash("Login successful!", "success")
                return redirect(url_for("student_dashboard"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")




@app.route("/logout",methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out successfully.")
    return redirect(url_for("login"))
# ---------------- ADMIN ACCESS ----------------



def admin_required():
    return (
        current_user.is_authenticated
        and (current_user.role or "").strip().lower() == "admin"
    )





@app.route("/admin")
@login_required
def admin_dashboard():

    if not admin_required():
        flash("Access denied. Admin only.")
        return redirect(url_for("home"))

    total_students = User.query.filter_by(role="student").count()
    total_files = StudyFile.query.count()
    pending_requests = AccessRequest.query.filter_by(
        status="pending"
    ).count()

    students = User.query.filter_by(role="student").all()

    files = StudyFile.query.order_by(
        StudyFile.created_at.desc()
    ).all()

    requests = AccessRequest.query.filter_by(
        status="pending"
    ).all()

    request_details = []

    approved_permissions = FilePermission.query.filter_by(
        can_view=True
    ).all()

    permission_details = []

    for permission in approved_permissions:
        student = db.session.get(User, permission.user_id)
        study_file = db.session.get(StudyFile, permission.file_id)

        if student and study_file:
            permission_details.append({
                "user_id": student.id,
                "file_id": study_file.id,
                "student": student.username,
                "file": study_file.original_name
            })

    for item in requests:
        student = db.session.get(User, item.user_id)
        study_file = db.session.get(StudyFile, item.file_id)

        request_details.append({
            "id": item.id,
            "student": student.username if student else "Unknown",
            "file": study_file.original_name if study_file else "Unknown",
            "type": item.request_type,
            "date": item.created_at
        })
   
    # WEBSITE USAGE - ALL USERS
    total_usage_seconds = db.session.query(
        func.coalesce(func.sum(WebsiteUsage.duration_seconds), 0)
    ).scalar()

    usage_rows = db.session.query(
        User.username,
        WebsiteUsage.page_name,
        func.sum(WebsiteUsage.duration_seconds).label("duration_seconds")
    ).join(
        WebsiteUsage, WebsiteUsage.user_id == User.id
    ).filter(
        User.role == "student"
    ).group_by(
        User.id,
        User.username,
        WebsiteUsage.page_name
    ).all()

    usage_summary = [
        {
            "username": row.username,
            "page_name": row.page_name,
            "duration_seconds": row.duration_seconds
        }
        for row in usage_rows
    ]

    return render_template(
        "admin_dashboard.html",
        total_students=total_students,
        total_files=total_files,
        pending_requests=pending_requests,
        students=students,
        files=files,
        requests=request_details,
        permissions=permission_details,
        total_usage_seconds=total_usage_seconds,
        usage_summary=usage_summary
    )
# ---------------- GLOBAL PDF ACCESS ----------------

@app.route("/admin/grant-global-access/<int:user_id>", methods=["POST"])
@login_required
def grant_global_access(user_id):

    if current_user.role != "admin":
        abort(403)

    student = User.query.get_or_404(user_id)

    permission = GlobalFilePermission.query.filter_by(
        user_id=student.id
    ).first()

    if permission:
        permission.can_view_all = True
    else:
        permission = GlobalFilePermission(
            user_id=student.id,
            can_view_all=True
        )
        db.session.add(permission)

    db.session.commit()

    flash("Global PDF access granted successfully!")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/revoke-global-access/<int:user_id>", methods=["POST"])
@login_required
def revoke_global_access(user_id):

    if current_user.role != "admin":
        abort(403)

    permission = GlobalFilePermission.query.filter_by(
        user_id=user_id
    ).first()

    if permission:
        permission.can_view_all = False
        db.session.commit()

    flash("Global PDF access revoked!")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/upload", methods=["POST"])
@login_required
def admin_upload():

    if current_user.role != "admin":
        abort(403)

    uploaded_file = request.files.get("pdf")
    subject = request.form.get("subject", "").strip()
    description = request.form.get("description", "").strip()

    if not uploaded_file or not uploaded_file.filename:
        flash("Please select a PDF file.")
        return redirect(url_for("admin_dashboard"))

    if not uploaded_file.filename.lower().endswith(".pdf"):
        flash("Only PDF files are allowed.")
        return redirect(url_for("admin_dashboard"))

    if not subject:
        flash("Please enter a subject.")
        return redirect(url_for("admin_dashboard"))

    original_name = secure_filename(uploaded_file.filename)
    stored_name = str(uuid.uuid4()) + ".pdf"

    file_path = os.path.join(UPLOAD_FOLDER, stored_name)
    uploaded_file.save(file_path)

    study_file = StudyFile(
        original_name=original_name,
        stored_name=stored_name,
        subject=subject,
        description=description,
        uploaded_by=current_user.id
    )

    db.session.add(study_file)
    db.session.commit()
    log_activity(
        current_user.id,
        "PDF Uploaded",
        f"Uploaded {original_name} for {subject}"
    )

    flash("PDF uploaded successfully!")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/delete-study-file/<int:file_id>", methods=["POST"])
@login_required
def delete_study_file(file_id):

    if current_user.role != "admin":
        abort(403)

    study_file = StudyFile.query.get_or_404(file_id)

    # Delete related permissions
    FilePermission.query.filter_by(
        file_id=study_file.id
    ).delete(synchronize_session=False)

    # Delete related access requests
    AccessRequest.query.filter_by(
        file_id=study_file.id
    ).delete(synchronize_session=False)

    # Delete PDF from database
    db.session.delete(study_file)
    db.session.commit()

    # Delete physical PDF
    file_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        study_file.stored_name
    )

    if os.path.exists(file_path):
        os.remove(file_path)

    flash("Study material deleted successfully!", "success")
    return redirect(url_for("admin_dashboard"))


# STUDENT STUDY MATERIALS

@app.route("/study-materials")
@login_required
def student_materials():

    if current_user.role != "student":
        return redirect(url_for("admin_dashboard"))

    search_query = request.args.get("search", "").strip()
    selected_subject = request.args.get("subject", "").strip()

    all_files = StudyFile.query.order_by(
        StudyFile.created_at.desc()
    ).all()

    # Subject filter options
    subjects = sorted(set(
        file.subject for file in all_files if file.subject
    ))

    materials = []

    for file in all_files:

        # Search by PDF name, subject or description
        searchable_text = (
            f"{file.original_name} "
            f"{file.subject} "
            f"{file.description or ''}"
        ).lower()

        if search_query.lower() not in searchable_text:
            continue

        # Filter by subject
        if selected_subject and file.subject != selected_subject:
            continue

        permission = FilePermission.query.filter_by(
            user_id=current_user.id,
            file_id=file.id
        ).first()

        latest_request = AccessRequest.query.filter_by(
            user_id=current_user.id,
            file_id=file.id
        ).order_by(
            AccessRequest.created_at.desc()
        ).first()

        if permission and permission.can_view:
            status = "approved"

        elif latest_request:
            status = latest_request.status

        else:
            status = "not_requested"

        materials.append({
            "id": file.id,
            "name": file.original_name,
            "subject": file.subject,
            "description": file.description,
            "status": status
        })

    return render_template(
        "student_materials.html",
        materials=materials,
        subjects=subjects,
        search_query=search_query,
        selected_subject=selected_subject
    )


# STUDENT ACCESS REQUEST

@app.route("/study-materials/request/<int:file_id>", methods=["POST"])
@login_required
def request_file_access(file_id):

    if current_user.role != "student":
        abort(403)

    study_file = db.session.get(StudyFile, file_id)

    if not study_file:
        abort(404)

    permission = FilePermission.query.filter_by(
        user_id=current_user.id,
        file_id=file_id
    ).first()

    if permission and permission.can_view:
        flash("You already have access to this PDF.")
        return redirect(url_for("student_materials"))

    existing_request = AccessRequest.query.filter_by(
        user_id=current_user.id,
        file_id=file_id,
        status="pending"
    ).first()

    if existing_request:
        flash("Your request is already pending.")
        return redirect(url_for("student_materials"))

    new_request = AccessRequest(
        user_id=current_user.id,
        file_id=file_id,
        request_type="view",
        status="pending"
    )

    db.session.add(new_request)
    db.session.commit()
    log_activity(
        current_user.id,
        "Access Requested",
        f"Requested access to {study_file.original_name}"
    )

    flash("Access request sent to admin successfully!")
    return redirect(url_for("student_materials"))
# SECURE PDF VIEW ROUTE

@app.route("/study-materials/view/<int:file_id>")
@login_required
def view_study_pdf(file_id):

    study_file = db.session.get(StudyFile, file_id)

    if not study_file:
        abort(404)

    if current_user.role != "admin":
        permission = FilePermission.query.filter_by(
            user_id=current_user.id,
            file_id=file_id,
            can_view=True
        ).first()

        if not permission:
            abort(403)

    file_path = os.path.join(
        UPLOAD_FOLDER,
        study_file.stored_name
    )

    if not os.path.isfile(file_path):
        abort(404)
    log_activity(
        current_user.id,
        "PDF Viewed",
        f"Opened {study_file.original_name}"
    )
    return send_file(
        file_path,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=study_file.original_name
    )
# REVOKE STUDENT PDF ACCESS

@app.route("/admin/revoke/<int:user_id>/<int:file_id>", methods=["POST"])
@login_required
def revoke_access(user_id, file_id):

    if current_user.role != "admin":
        abort(403)

    permission = FilePermission.query.filter_by(
        user_id=user_id,
        file_id=file_id
    ).first()

    if not permission:
        flash("Permission not found.")
        return redirect(url_for("admin_dashboard"))

    db.session.delete(permission)
    db.session.commit()
    log_activity(
        current_user.id,
        "Access Revoked",
        f"Revoked PDF access for user ID {user_id}, file ID {file_id}"
    )

    flash("Student PDF access revoked successfully!")
    return redirect(url_for("admin_dashboard"))
# APPROVE STUDENT ACCESS REQUEST

@app.route("/admin/approve/<int:request_id>", methods=["POST"])
@login_required
def approve_request(request_id):

    if current_user.role != "admin":
        abort(403)

    access_request = db.session.get(AccessRequest, request_id)

    if not access_request:
        abort(404)

    if access_request.status != "pending":
        flash("This request has already been processed.")
        return redirect(url_for("admin_dashboard"))

    permission = FilePermission.query.filter_by(
        user_id=access_request.user_id,
        file_id=access_request.file_id
    ).first()

    if not permission:
        permission = FilePermission(
            user_id=access_request.user_id,
            file_id=access_request.file_id
        )
        db.session.add(permission)

    if access_request.request_type == "edit":
        permission.can_view = True
        permission.can_edit = True
    else:
        permission.can_view = True

    access_request.status = "approved"

    db.session.commit()
    log_activity(
        current_user.id,
        "Access Approved",
        f"Approved PDF access for user ID {access_request.user_id}"
    )

    flash("Student access approved successfully!")
    return redirect(url_for("admin_dashboard"))


# REJECT STUDENT ACCESS REQUEST

@app.route("/admin/reject/<int:request_id>", methods=["POST"])
@login_required
def reject_request(request_id):

    if current_user.role != "admin":
        abort(403)

    access_request = db.session.get(AccessRequest, request_id)

    if not access_request:
        abort(404)

    if access_request.status != "pending":
        flash("This request has already been processed.")
        return redirect(url_for("admin_dashboard"))

    access_request.status = "rejected"

    db.session.commit()
    log_activity(
        current_user.id,
        "Access Rejected",
        f"Rejected PDF access for user ID {access_request.user_id}"
    )

    flash("Student request rejected.")
    return redirect(url_for("admin_dashboard"))

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/study-planner")
def study_planner():
    return render_template("study_planner.html")


@app.route("/daily-planner")
def daily_planner():
    return render_template("daily_planner.html")


@app.route("/notes")
def notes():
    return render_template("notes.html")


@app.route("/quiz")
def quiz():
    return render_template("quiz.html")


@app.route("/todo")
def todo():
    return render_template("todo.html")


@app.route("/goal-tracker")
def goal_tracker():
    return render_template("goal_tracker.html")

@app.route("/productivity-manager")
def productivity_manager():
    return render_template("productivity_manager.html")


@app.route("/assistant")
def assistant():
    return render_template("assistant.html")


@app.route("/career-opportunities")
def career_opportunities():
    return render_template("career_opportunities.html")

@app.route("/calculator")
def calculator():
    return render_template("calculator.html")


@app.route("/pdf-tools")
def pdf_tools():
    return render_template("pdf_tools.html")


@app.route("/unit-converter")
def unit_converter():
    return render_template("unit_converter.html")


# -------------------- STUDY PLANNER API --------------------

@app.route("/api/tasks", methods=["GET", "POST"])
def study_tasks():
    tasks = load_data("study_tasks.json")

    if request.method == "GET":
        return jsonify(tasks)

    data = get_json()

    subject = data.get("subject", "").strip()
    topic = data.get("topic", "").strip()
    study_date = data.get("date", data.get("study_date", "")).strip()

    if not subject or not topic:
        return jsonify({"error": "Subject and topic are required."}), 400

    task = {
        "id": next_id(tasks),
        "subject": subject,
        "topic": topic,
        "study_date": study_date,
        "completed": False
    }

    tasks.append(task)
    save_data("study_tasks.json", tasks)

    return jsonify(task), 201


@app.route("/api/tasks/<int:task_id>", methods=["PUT", "DELETE"])
def study_task_detail(task_id):
    tasks = load_data("study_tasks.json")
    task = next((item for item in tasks if item.get("id") == task_id), None)

    if task is None:
        return jsonify({"error": "Task not found."}), 404

    if request.method == "DELETE":
        tasks.remove(task)
        save_data("study_tasks.json", tasks)
        return jsonify({"message": "Task deleted."})

    data = get_json()

    if "completed" in data:
        task["completed"] = bool(data["completed"])

    if "subject" in data:
        task["subject"] = str(data["subject"]).strip()

    if "topic" in data:
        task["topic"] = str(data["topic"]).strip()

    if "date" in data or "study_date" in data:
        task["study_date"] = str(
            data.get("date", data.get("study_date", ""))
        ).strip()

    save_data("study_tasks.json", tasks)
    return jsonify(task)


# -------------------- DAILY PLANNER API --------------------

@app.route("/api/daily-planner", methods=["GET", "POST"])
def daily_planner_api():
    tasks = load_data("daily_planner.json")

    if request.method == "GET":
        return jsonify(tasks)

    data = get_json()
    task_name = data.get("task", "").strip()
    task_time = data.get("time", "").strip()

    if not task_name:
        return jsonify({"error": "Please enter a task."}), 400

    task = {
        "task": task_name,
        "time": task_time,
        "completed": False
    }

    tasks.append(task)
    save_data("daily_planner.json", tasks)

    return jsonify(task), 201


@app.route("/api/daily-planner/reset", methods=["POST"])
def reset_daily_planner():
    data = request.get_json(silent=True)

    if isinstance(data, list):
        tasks = data
    elif isinstance(data, dict):
        tasks = data.get("tasks", [])
    else:
        tasks = []

    if not isinstance(tasks, list):
        return jsonify({"error": "Invalid task list."}), 400

    save_data("daily_planner.json", tasks)
    return jsonify({"message": "Daily planner updated.", "tasks": tasks})


# -------------------- NOTES API --------------------

@app.route("/api/notes", methods=["GET", "POST"])
def notes_api():
    notes_list = load_data("notes.json")

    if request.method == "GET":
        return jsonify(notes_list)

    data = get_json()
    title = data.get("title", "").strip()
    content = data.get("content", "").strip()

    if not title or not content:
        return jsonify({"error": "Title and content are required."}), 400

    note = {
        "id": next_id(notes_list),
        "title": title,
        "content": content
    }

    notes_list.append(note)
    save_data("notes.json", notes_list)

    return jsonify(note), 201


@app.route("/api/notes/<int:note_id>", methods=["PUT", "DELETE"])
def note_detail(note_id):
    notes_list = load_data("notes.json")
    note = next((item for item in notes_list if item.get("id") == note_id), None)

    if note is None:
        return jsonify({"error": "Note not found."}), 404

    if request.method == "DELETE":
        notes_list.remove(note)
        save_data("notes.json", notes_list)
        return jsonify({"message": "Note deleted."})

    data = get_json()

    if "title" in data:
        note["title"] = str(data["title"]).strip()

    if "content" in data:
        note["content"] = str(data["content"]).strip()

    save_data("notes.json", notes_list)
    return jsonify(note)


# -------------------- TO-DO API --------------------

@app.route("/api/todos", methods=["GET", "POST"])
def todos_api():
    todos = load_data("todos.json")

    if request.method == "GET":
        return jsonify(todos)

    data = get_json()
    title = data.get("title", data.get("task", "")).strip()
    due_date = data.get("due_date", "")

    if not title:
        return jsonify({"error": "Please enter a task."}), 400

    todo_item = {
        "id": next_id(todos),
        "title": title,
        "due_date": due_date,
        "completed": False
    }

    todos.append(todo_item)
    save_data("todos.json", todos)

    return jsonify(todo_item), 201


@app.route("/api/todos/<int:todo_id>", methods=["PUT", "DELETE"])
def todo_detail(todo_id):
    todos = load_data("todos.json")
    todo_item = next(
        (item for item in todos if item.get("id") == todo_id),
        None
    )

    if todo_item is None:
        return jsonify({"error": "To-do item not found."}), 404

    if request.method == "DELETE":
        todos.remove(todo_item)
        save_data("todos.json", todos)
        return jsonify({"message": "To-do deleted."})

    data = get_json()

    if "completed" in data:
        todo_item["completed"] = bool(data["completed"])

    if "title" in data:
        todo_item["title"] = str(data["title"]).strip()

    if "due_date" in data:
        todo_item["due_date"] = data["due_date"]

    save_data("todos.json", todos)
    return jsonify(todo_item)


# Old To-Do API compatibility
@app.route("/api/todo", methods=["GET", "POST", "DELETE"])
def old_todo_api():
    todos = load_data("todos.json")

    if request.method == "GET":
        return jsonify(todos)

    data = get_json()

    if request.method == "POST":
        title = data.get("task", data.get("title", "")).strip()

        if not title:
            return jsonify({"error": "Please enter a task."}), 400

        item = {
            "id": next_id(todos),
            "title": title,
            "due_date": "",
            "completed": False
        }

        todos.append(item)
        save_data("todos.json", todos)
        return jsonify(item), 201

    task_id = data.get("id")

    if task_id is not None:
        todos = [item for item in todos if item.get("id") != task_id]
        save_data("todos.json", todos)

    return jsonify({"message": "To-do updated."})


# -------------------- GOAL TRACKER API --------------------

@app.route("/api/goals", methods=["GET", "POST"])
def goals_api():
    goals = load_data("goals.json")

    if request.method == "GET":
        return jsonify(goals)

    data = get_json()
    goal_text = data.get("goal", "").strip()

    if not goal_text:
        return jsonify({"error": "Please enter a goal."}), 400

    goal = {
        "id": next_id(goals),
        "goal": goal_text,
        "progress": 0
    }

    goals.append(goal)
    save_data("goals.json", goals)

    return jsonify(goal), 201


@app.route("/api/goals/<int:goal_id>", methods=["PUT", "DELETE"])
def goal_detail(goal_id):
    goals = load_data("goals.json")
    goal = next((item for item in goals if item.get("id") == goal_id), None)

    if goal is None:
        return jsonify({"error": "Goal not found."}), 404

    if request.method == "DELETE":
        goals.remove(goal)
        save_data("goals.json", goals)
        return jsonify({"message": "Goal deleted."})

    data = get_json()

    if "goal" in data:
        goal["goal"] = str(data["goal"]).strip()

    if "progress" in data:
        try:
            progress = int(data["progress"])
            goal["progress"] = max(0, min(100, progress))
        except (ValueError, TypeError):
            return jsonify({"error": "Progress must be a number."}), 400

    save_data("goals.json", goals)
    return jsonify(goal)


# -------------------- AI ASSISTANT API --------------------

@app.route("/api/assistant", methods=["POST"])
def ai_assistant():
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        return jsonify({
            "error": "Gemini API key not found. Check your .env file."
        }), 500

    data = get_json()
    message = data.get("message", "").strip()

    if not message:
        return jsonify({"error": "Please enter a question."}), 400

    try:
        from google import genai

        client = genai.Client(api_key=api_key)

        response = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=message
        )

        answer = response.text or "Sorry, I could not generate a response."

        return jsonify({"response": answer, "answer": answer})

    except Exception as error:
        print("Gemini API error:", error)
        return jsonify({
            "error": "AI Assistant could not respond. Please check your API key and internet connection."
        }), 500


# -------------------- ERROR HANDLER --------------------

@app.errorhandler(404)
def page_not_found(error):
    return "Page not found. Please check the URL.", 404


# -------------------- RUN APPLICATION --------------------
with app.app_context():
    db.create_all()
    print("SmartLife Hub database tables created successfully!")
@app.route("/generate-quiz", methods=["POST"])
@login_required
def generate_quiz():
    if not ai_client:
        return jsonify({
            "success": False,
            "message": "Gemini API key is missing. Check your .env file."
        }), 500

    data = request.get_json(silent=True) or {}

    topic = data.get("topic", "").strip()
    difficulty = data.get("difficulty", "medium")
    question_count = data.get("question_count", 5)

    try:
        question_count = int(question_count)
    except (TypeError, ValueError):
        question_count = 5

    if not topic:
        return jsonify({
            "success": False,
            "message": "Please enter a topic."
        }), 400

    if not 1 <= question_count <= 20:
        return jsonify({
            "success": False,
            "message": "Choose between 1 and 20 questions."
        }), 400

    if difficulty not in ["easy", "medium", "hard"]:
        difficulty = "medium"

    prompt = f"""
Create {question_count} multiple-choice questions about: {topic}

Difficulty: {difficulty}

Return ONLY valid JSON in this exact format:
{{
  "questions": [
    {{
      "question": "Question text",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_answer": "Option A",
      "explanation": "Short explanation"
    }}
  ]
}}

Do not include Markdown or code fences.
"""

    try:
        response = ai_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )

        result_text = response.text.strip()

        if result_text.startswith("```"):
            result_text = result_text.split("\n", 1)[1]
            result_text = result_text.rsplit("```", 1)[0].strip()

        quiz_data = json.loads(result_text)
        questions = quiz_data.get("questions", [])

        if len(questions) != question_count:
            raise ValueError("AI returned an incorrect number of questions.")

        for q in questions:
            if not all(key in q for key in [
                "question", "options", "correct_answer", "explanation"
            ]):
                raise ValueError("A question is missing required fields.")

            if (
                not isinstance(q["options"], list)
                or len(q["options"]) != 4
                or q["correct_answer"] not in q["options"]
            ):
                raise ValueError("AI returned an invalid question.")

        quiz = Quiz(
            title=f"{topic} Quiz",
            topic=topic,
            difficulty=difficulty,
            duration_minutes=15,
            questions_json=json.dumps(questions),
            created_by=current_user.id
        )

        db.session.add(quiz)
        db.session.commit()

        return jsonify({
            "success": True,
            "quiz_id": quiz.id,
            "message": "Quiz generated successfully!"
        })

    except Exception as e:
        db.session.rollback()
        app.logger.exception("Quiz generation failed")

        return jsonify({
            "success": False,
            "message": "Quiz could not be generated. Please try again."
        }), 500  

@app.route("/generate-pdf-quiz", methods=["POST"])
@login_required
def generate_pdf_quiz():
    if not ai_client:
        return jsonify({
            "success": False,
            "message": "Gemini API key is missing."
        }), 500

    pdf_file = request.files.get("pdf")

    if not pdf_file or not pdf_file.filename:
        return jsonify({
            "success": False,
            "message": "Please select a PDF file."
        }), 400

    if not pdf_file.filename.lower().endswith(".pdf"):
        return jsonify({
            "success": False,
            "message": "Only PDF files are allowed."
        }), 400

    try:
        reader = PdfReader(pdf_file)

        if reader.is_encrypted:
            return jsonify({
                "success": False,
                "message": "Password-protected PDFs are not supported."
            }), 400

        total_pages = len(reader.pages)

        page_mode = request.form.get("page_mode", "all")

        if page_mode == "range":
            start_page = int(request.form.get("start_page", 1))
            end_page = int(request.form.get("end_page", total_pages))

            if (
                start_page < 1
                or end_page < start_page
                or end_page > total_pages
            ):
                return jsonify({
                    "success": False,
                    "message": f"Choose pages between 1 and {total_pages}."
                }), 400

            selected_pages = reader.pages[start_page - 1:end_page]
        else:
            selected_pages = reader.pages

        pdf_text = "\n".join(
            page.extract_text() or ""
            for page in selected_pages
        ).strip()

        if len(pdf_text) < 100:
            return jsonify({
                "success": False,
                "message": "No readable text found. Please upload a text-based PDF."
            }), 400

        pdf_text = pdf_text[:30000]

        difficulty = request.form.get("difficulty", "medium")
        if difficulty not in ["easy", "medium", "hard"]:
            difficulty = "medium"

        question_count = int(request.form.get("question_count", 5))

        if not 1 <= question_count <= 20:
            return jsonify({
                "success": False,
                "message": "Choose between 1 and 20 questions."
            }), 400

        duration = int(request.form.get("duration", 15))
        duration = max(1, min(duration, 180))

        prompt = f"""
Create exactly {question_count} multiple-choice questions
using ONLY the following PDF content.

Difficulty: {difficulty}

PDF CONTENT:
{pdf_text}

Return ONLY valid JSON in this format:
{{
  "questions": [
    {{
      "question": "Question text",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_answer": "Option A",
      "explanation": "Short explanation"
    }}
  ]
}}

Every question must have exactly four options.
The correct_answer must exactly match one option.
Do not add outside information.
Do not include Markdown or code fences.
"""

        response = ai_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )

        result_text = response.text.strip()

        if result_text.startswith("```"):
            result_text = result_text.split("\n", 1)[1]
            result_text = result_text.rsplit("```", 1)[0].strip()

        quiz_data = json.loads(result_text)
        questions = quiz_data.get("questions", [])

        if len(questions) != question_count:
            raise ValueError("Incorrect question count.")

        for q in questions:
            if not all(key in q for key in [
                "question", "options", "correct_answer", "explanation"
            ]):
                raise ValueError("Missing question fields.")

            if (
                not isinstance(q["options"], list)
                or len(q["options"]) != 4
                or q["correct_answer"] not in q["options"]
            ):
                raise ValueError("Invalid question format.")

        quiz = Quiz(
            title=f"{pdf_file.filename.rsplit('.', 1)[0]} Quiz",
            topic="PDF Based Quiz",
            difficulty=difficulty,
            duration_minutes=duration,
            questions_json=json.dumps(questions),
            created_by=current_user.id
        )

        db.session.add(quiz)
        db.session.commit()

        return jsonify({
            "success": True,
            "quiz_id": quiz.id,
            "message": "PDF quiz generated successfully!"
        })

    except (ValueError, json.JSONDecodeError):
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": "Could not read the PDF or generate valid questions. Please check the PDF and try again."
        }), 400

    except Exception:
        db.session.rollback()
        app.logger.exception("PDF quiz generation failed")
        return jsonify({
            "success": False,
            "message": "PDF quiz generation failed. Please try again."
        }), 500
    
@app.route("/quiz/<int:quiz_id>")
@login_required
def open_quiz(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    if quiz.created_by != current_user.id and current_user.role != "admin":
        return "You are not authorized to access this quiz.", 403

    questions = json.loads(quiz.questions_json)

    safe_questions = []

    for q in questions:
        safe_questions.append({
            "question": q["question"],
            "options": q["options"]
        })

    return render_template(
        "quiz.html",
        quiz=quiz,
        questions=safe_questions
    )

@app.route("/submit-quiz/<int:quiz_id>", methods=["POST"])
@login_required
def submit_quiz_result(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)

    if quiz.created_by != current_user.id and current_user.role != "admin":
        return jsonify({
            "success": False,
            "message": "Unauthorized access."
        }), 403

    data = request.get_json(silent=True) or {}
    answers = data.get("answers", {})
    tab_switch_count = data.get("tab_switches", 0)

    questions = json.loads(quiz.questions_json)

    score = 0
    results = []

    for index, question in enumerate(questions):
        selected = answers.get(str(index))
        correct = question["correct_answer"]

        is_correct = selected == correct

        if is_correct:
            score += 1

        results.append({
            "question": question["question"],
            "selected_answer": selected,
            "correct_answer": correct,
            "is_correct": is_correct,
            "explanation": question["explanation"]
        })

    attempt = QuizAttempt(
        quiz_id=quiz.id,
        user_id=current_user.id,
        answers_json=json.dumps(answers),
        score=score,
        total_questions=len(questions),
        tab_switches=tab_switch_count,
        submitted=True,
        submitted_at=datetime.utcnow()
    )

    db.session.add(attempt)
    db.session.commit()

    return jsonify({
        "success": True,
        "score": score,
        "total": len(questions),
        "percentage": round((score / len(questions)) * 100, 2),
        "cheating_detected": tab_switch_count >= 2,
        "results": results
    })

# ---------------- STUDENT DASHBOARD ----------------


@app.route("/student-dashboard")
@login_required
def student_dashboard():

    if current_user.role != "student":
        return redirect(url_for("admin_dashboard"))

    quiz_attempts = QuizAttempt.query.filter_by(
        user_id=current_user.id,
        submitted=True
    ).order_by(
        QuizAttempt.submitted_at.desc()
    ).all()

    quiz_results = []

    for attempt in quiz_attempts:
        quiz = db.session.get(Quiz, attempt.quiz_id)

        percentage = 0

        if attempt.total_questions:
            percentage = round(
                (attempt.score / attempt.total_questions) * 100,
                2
            )

        quiz_results.append({
            "quiz_title": quiz.title if quiz else "Deleted Quiz",
            "topic": quiz.topic if quiz else "Unknown",
            "score": attempt.score,
            "total": attempt.total_questions,
            "percentage": percentage,
            "date": attempt.submitted_at,
            "cheating": attempt.tab_switches >= 2
        })

    # TOTAL WEBSITE USAGE
    total_usage_seconds = db.session.query(
        func.coalesce(func.sum(WebsiteUsage.duration_seconds), 0)
    ).filter_by(
        user_id=current_user.id
    ).scalar()

    # PAGE-WISE USAGE
    usage_rows = db.session.query(
        WebsiteUsage.page_name,
        func.sum(WebsiteUsage.duration_seconds).label("duration_seconds")
    ).filter_by(
        user_id=current_user.id
    ).group_by(
        WebsiteUsage.page_name
    ).all()

    usage_summary = {
        row.page_name: row.duration_seconds
        for row in usage_rows
    }

    # RECENT WEBSITE ACTIVITY
    recent_usage = WebsiteUsage.query.filter_by(
        user_id=current_user.id
    ).order_by(
        WebsiteUsage.created_at.desc()
    ).limit(10).all()

    return render_template(
        "student_dashboard.html",
        quiz_results=quiz_results,
        total_usage_seconds=total_usage_seconds,
        usage_summary=usage_summary,
        recent_usage=recent_usage
    )

# ---------------- WEBSITE USAGE API ----------------

@app.route("/api/website-usage", methods=["POST"])
@login_required
def save_website_usage():

    data = request.get_json(silent=True) or {}

    page_name = data.get("page_name", "").strip()
    duration = data.get("duration_seconds", 0)

    allowed_pages = [
        "Home",
        "Education",
        "Study Materials",
        "Career",
        "AI Assistant",
        "Productivity",
        "Quiz",
        "Tools"
    ]

    if page_name not in allowed_pages:
        return jsonify({
            "success": False,
            "message": "Invalid page name"
        }), 400

    try:
        duration = int(duration)
    except (ValueError, TypeError):
        return jsonify({
            "success": False,
            "message": "Invalid duration"
        }), 400

    if duration <= 0 or duration > 300:
        return jsonify({
            "success": False,
            "message": "Invalid duration"
        }), 400

    usage = WebsiteUsage(
        user_id=current_user.id,
        page_name=page_name,
        duration_seconds=duration
    )

    db.session.add(usage)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Usage saved"
    })
  
if __name__ == "__main__":
    app.run(debug=True)
