
from flask import (
    Flask, render_template, request, redirect,
    url_for, send_from_directory, abort, flash, session
)
import sqlite3
import os
import uuid
import calendar
from datetime import date
from functools import wraps
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "taskflow-development-secret-key-change-this"
)

DATABASE = "taskflow.db"
UPLOAD_FOLDER = "uploads"

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {
    "jpg", "jpeg", "png", "webp",
    "pdf", "doc", "docx", "xls", "xlsx", "txt"
}


# DATABASE CONNECTION

def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


# LOGIN PROTECTION

def login_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))

        return route_function(*args, **kwargs)

    return wrapper


# FILE HELPERS

def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def save_attachment(connection, project_id, file):
    original_name = secure_filename(file.filename)

    if not original_name or not allowed_file(original_name):
        return False

    extension = original_name.rsplit(".", 1)[1].lower()
    stored_name = f"{uuid.uuid4().hex}.{extension}"

    file_path = os.path.join(UPLOAD_FOLDER, stored_name)
    file.save(file_path)

    connection.execute("""
        INSERT INTO attachments
        (project_id, original_name, stored_name, file_type)
        VALUES (?, ?, ?, ?)
    """, (project_id, original_name, stored_name, extension))

    return True


# CREATE DATABASE

def create_database():
    connection = get_db_connection()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            due_date TEXT
        )
    """)

    task_columns = [
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(tasks)"
        ).fetchall()
    ]

    if "due_date" not in task_columns:
        connection.execute(
            "ALTER TABLE tasks ADD COLUMN due_date TEXT"
        )

    if "user_id" not in task_columns:
        connection.execute(
            "ALTER TABLE tasks ADD COLUMN user_id INTEGER"
        )

    connection.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            status TEXT DEFAULT 'Active'
        )
    """)

    project_columns = [
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(projects)"
        ).fetchall()
    ]

    if "due_date" not in project_columns:
        connection.execute(
            "ALTER TABLE projects ADD COLUMN due_date TEXT"
        )

    if "user_id" not in project_columns:
        connection.execute(
            "ALTER TABLE projects ADD COLUMN user_id INTEGER"
        )

    connection.execute("""
        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            file_type TEXT,
            upload_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (project_id) REFERENCES projects(id)
        )
    """)

    connection.commit()
    connection.close()


# REGISTER

@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("home"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password or not confirm_password:
            flash("Please complete all fields.", "error")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("register"))

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("register"))

        connection = get_db_connection()

        existing_user = connection.execute(
            "SELECT id FROM users WHERE email = ?",
            (email,)
        ).fetchone()

        if existing_user:
            connection.close()
            flash("An account with this email already exists.", "error")
            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)

        cursor = connection.execute("""
            INSERT INTO users (name, email, password)
            VALUES (?, ?, ?)
        """, (name, email, hashed_password))

        user_id = cursor.lastrowid

        # Transfer existing unassigned data to the first account.
        connection.execute(
            "UPDATE tasks SET user_id = ? WHERE user_id IS NULL",
            (user_id,)
        )

        connection.execute(
            "UPDATE projects SET user_id = ? WHERE user_id IS NULL",
            (user_id,)
        )

        connection.commit()
        connection.close()

        session.clear()
        session["user_id"] = user_id
        session["user_name"] = name

        flash("Your account has been created successfully!", "success")
        return redirect(url_for("home"))

    return render_template("register.html")


# LOGIN

@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("home"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        connection = get_db_connection()

        user = connection.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,)
        ).fetchone()

        connection.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]

            return redirect(url_for("home"))

        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))

    return render_template("login.html")


# LOGOUT

@app.route("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# DASHBOARD

@app.route("/")
@login_required
def home():
    user_id = session["user_id"]
    connection = get_db_connection()

    total_tasks = connection.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id = ?",
        (user_id,)
    ).fetchone()[0]

    completed_tasks = connection.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id = ? AND status = 'Completed'",
        (user_id,)
    ).fetchone()[0]

    pending_tasks = total_tasks - completed_tasks

    total_projects = connection.execute(
        "SELECT COUNT(*) FROM projects WHERE user_id = ?",
        (user_id,)
    ).fetchone()[0]

    completed_projects = connection.execute(
        "SELECT COUNT(*) FROM projects WHERE user_id = ? AND status = 'Completed'",
        (user_id,)
    ).fetchone()[0]

    active_projects = total_projects - completed_projects

    progress = round(
        (completed_tasks / total_tasks) * 100
    ) if total_tasks > 0 else 0

    connection.close()

    return render_template(
        "index.html",
        total_tasks=total_tasks,
        completed_tasks=completed_tasks,
        pending_tasks=pending_tasks,
        total_projects=total_projects,
        completed_projects=completed_projects,
        active_projects=active_projects,
        progress=progress
    )


# CALENDAR

@app.route("/calendar")
@login_required
def calendar_page():
    today = date.today()
    user_id = session["user_id"]

    try:
        year = int(request.args.get("year", today.year))
        month = int(request.args.get("month", today.month))

        if month < 1 or month > 12:
            raise ValueError

        if year < 2000 or year > 2100:
            raise ValueError

    except ValueError:
        year = today.year
        month = today.month

    connection = get_db_connection()

    all_tasks = connection.execute("""
        SELECT * FROM tasks
        WHERE user_id = ?
        ORDER BY due_date ASC, id DESC
    """, (user_id,)).fetchall()

    all_projects = connection.execute("""
        SELECT * FROM projects
        WHERE user_id = ?
        ORDER BY due_date ASC, id DESC
    """, (user_id,)).fetchall()

    connection.close()

    tasks_by_date = {}
    projects_by_date = {}

    for task in all_tasks:
        task = dict(task)
        task_date = task.get("due_date")

        if task_date:
            tasks_by_date.setdefault(task_date, []).append(task)

    for project in all_projects:
        project = dict(project)
        project_date = project.get("due_date")

        if project_date:
            projects_by_date.setdefault(project_date, []).append(project)

    weeks = calendar.monthcalendar(year, month)

    previous_month = month - 1
    previous_year = year

    if previous_month == 0:
        previous_month = 12
        previous_year -= 1

    next_month = month + 1
    next_year = year

    if next_month == 13:
        next_month = 1
        next_year += 1

    return render_template(
        "calendar.html",
        year=year,
        month=month,
        month_name=calendar.month_name[month],
        weeks=weeks,
        tasks_by_date=tasks_by_date,
        projects_by_date=projects_by_date,
        all_tasks=[dict(task) for task in all_tasks],
        all_projects=[dict(project) for project in all_projects],
        today=today.isoformat(),
        previous_month=previous_month,
        previous_year=previous_year,
        next_month=next_month,
        next_year=next_year
    )


# TASKS

@app.route("/tasks")
@login_required
def tasks():
    user_id = session["user_id"]
    connection = get_db_connection()

    all_tasks = connection.execute(
        "SELECT * FROM tasks WHERE user_id = ? ORDER BY id DESC",
        (user_id,)
    ).fetchall()

    connection.close()

    return render_template("tasks.html", tasks=all_tasks)


@app.route("/add-task", methods=["POST"])
@login_required
def add_task():
    title = request.form.get("title", "").strip()
    due_date = request.form.get("due_date", "").strip() or None

    if title:
        connection = get_db_connection()

        connection.execute(
            "INSERT INTO tasks (title, due_date, user_id) VALUES (?, ?, ?)",
            (title, due_date, session["user_id"])
        )

        connection.commit()
        connection.close()

    return redirect(url_for("tasks"))


@app.route("/complete-task/<int:task_id>", methods=["POST"])
@login_required
def complete_task(task_id):
    connection = get_db_connection()

    connection.execute(
        "UPDATE tasks SET status = 'Completed' WHERE id = ? AND user_id = ?",
        (task_id, session["user_id"])
    )

    connection.commit()
    connection.close()

    return redirect(url_for("tasks"))


@app.route("/delete-task/<int:task_id>", methods=["POST"])
@login_required
def delete_task(task_id):
    connection = get_db_connection()

    connection.execute(
        "DELETE FROM tasks WHERE id = ? AND user_id = ?",
        (task_id, session["user_id"])
    )

    connection.commit()
    connection.close()

    return redirect(url_for("tasks"))


# PROJECTS

@app.route("/projects")
@login_required
def projects():
    user_id = session["user_id"]
    connection = get_db_connection()

    all_projects = connection.execute(
        "SELECT * FROM projects WHERE user_id = ? ORDER BY id DESC",
        (user_id,)
    ).fetchall()

    all_attachments = connection.execute("""
        SELECT attachments.*
        FROM attachments
        JOIN projects ON attachments.project_id = projects.id
        WHERE projects.user_id = ?
        ORDER BY attachments.id DESC
    """, (user_id,)).fetchall()

    project_attachments = {}

    for attachment in all_attachments:
        project_id = attachment["project_id"]

        if project_id not in project_attachments:
            project_attachments[project_id] = []

        project_attachments[project_id].append(attachment)

    connection.close()

    return render_template(
        "projects.html",
        projects=all_projects,
        project_attachments=project_attachments
    )


# CREATE PROJECT WITH FILE AND DATE

@app.route("/add-project", methods=["POST"])
@login_required
def add_project():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    due_date = request.form.get("due_date", "").strip() or None

    file = request.files.get("file")

    if not name:
        return redirect(url_for("projects"))

    if file and file.filename:
        if not allowed_file(file.filename):
            return redirect(url_for("projects"))

    connection = get_db_connection()

    cursor = connection.execute(
        """
        INSERT INTO projects (name, description, due_date, user_id)
        VALUES (?, ?, ?, ?)
        """,
        (name, description, due_date, session["user_id"])
    )

    project_id = cursor.lastrowid

    if file and file.filename:
        save_attachment(connection, project_id, file)

    connection.commit()
    connection.close()

    return redirect(url_for("projects"))


@app.route("/complete-project/<int:project_id>", methods=["POST"])
@login_required
def complete_project(project_id):
    connection = get_db_connection()

    connection.execute(
        "UPDATE projects SET status = 'Completed' WHERE id = ? AND user_id = ?",
        (project_id, session["user_id"])
    )

    connection.commit()
    connection.close()

    return redirect(url_for("projects"))


@app.route("/delete-project/<int:project_id>", methods=["POST"])
@login_required
def delete_project(project_id):
    connection = get_db_connection()

    project = connection.execute(
        "SELECT id FROM projects WHERE id = ? AND user_id = ?",
        (project_id, session["user_id"])
    ).fetchone()

    if project:
        attachments = connection.execute(
            "SELECT stored_name FROM attachments WHERE project_id = ?",
            (project_id,)
        ).fetchall()

        for attachment in attachments:
            file_path = os.path.join(
                UPLOAD_FOLDER,
                attachment["stored_name"]
            )

            if os.path.exists(file_path):
                os.remove(file_path)

        connection.execute(
            "DELETE FROM attachments WHERE project_id = ?",
            (project_id,)
        )

        connection.execute(
            "DELETE FROM projects WHERE id = ? AND user_id = ?",
            (project_id, session["user_id"])
        )

    connection.commit()
    connection.close()

    return redirect(url_for("projects"))


# UPLOAD FILES TO EXISTING PROJECTS

@app.route("/upload-file/<int:project_id>", methods=["POST"])
@login_required
def upload_file(project_id):
    file = request.files.get("file")

    if not file or not file.filename:
        return redirect(url_for("projects"))

    if not allowed_file(file.filename):
        return redirect(url_for("projects"))

    connection = get_db_connection()

    project = connection.execute(
        "SELECT id FROM projects WHERE id = ? AND user_id = ?",
        (project_id, session["user_id"])
    ).fetchone()

    if not project:
        connection.close()
        abort(404)

    save_attachment(connection, project_id, file)

    connection.commit()
    connection.close()

    return redirect(url_for("projects"))


# VIEW UPLOADED FILES

@app.route("/uploads/<filename>")
@login_required
def uploaded_file(filename):
    connection = get_db_connection()

    attachment = connection.execute("""
        SELECT attachments.stored_name
        FROM attachments
        JOIN projects ON attachments.project_id = projects.id
        WHERE attachments.stored_name = ?
        AND projects.user_id = ?
    """, (filename, session["user_id"])).fetchone()

    connection.close()

    if not attachment:
        abort(404)

    return send_from_directory(UPLOAD_FOLDER, filename)


# DOWNLOAD FILES

@app.route("/download/<filename>")
@login_required
def download_file(filename):
    connection = get_db_connection()

    attachment = connection.execute("""
        SELECT attachments.stored_name
        FROM attachments
        JOIN projects ON attachments.project_id = projects.id
        WHERE attachments.stored_name = ?
        AND projects.user_id = ?
    """, (filename, session["user_id"])).fetchone()

    connection.close()

    if not attachment:
        abort(404)

    return send_from_directory(
        UPLOAD_FOLDER,
        filename,
        as_attachment=True
    )


# DELETE ATTACHMENT

@app.route("/delete-attachment/<int:attachment_id>", methods=["POST"])
@login_required
def delete_attachment(attachment_id):
    connection = get_db_connection()

    attachment = connection.execute("""
        SELECT attachments.*
        FROM attachments
        JOIN projects ON attachments.project_id = projects.id
        WHERE attachments.id = ?
        AND projects.user_id = ?
    """, (attachment_id, session["user_id"])).fetchone()

    if attachment:
        file_path = os.path.join(
            UPLOAD_FOLDER,
            attachment["stored_name"]
        )

        if os.path.exists(file_path):
            os.remove(file_path)

        connection.execute(
            "DELETE FROM attachments WHERE id = ?",
            (attachment_id,)
        )

        connection.commit()

    connection.close()

    return redirect(url_for("projects"))


# RUN APPLICATION

if __name__ == "__main__":
    create_database()
    app.run(debug=True)
