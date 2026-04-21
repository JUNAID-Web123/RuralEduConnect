import base64
import os
import sqlite3
import tempfile
from datetime import date
from flask import Flask, json, render_template, request, redirect, session, send_from_directory, jsonify, url_for
from werkzeug.utils import secure_filename
from deepface import DeepFace
import google.generativeai as genai
from flask import send_from_directory, abort
from openai import OpenAI
import firebase_admin
from firebase_admin import credentials, storage
from flask_cors import CORS

cred = credentials.Certificate("remote-classroom-b20d5-firebase-adminsdk-fbsvc-895e72474d.json")
firebase_admin.initialize_app(cred, {
    'storageBucket': 'remote-classroom-b20d5.appspot.com'
})
bucket = storage.bucket()

def upload_file(file):
    blob = bucket.blob(file.filename)
    blob.upload_from_file(file)
    return blob.public_url

genai.configure(api_key="AIzaSyDH8uxcdxqlMenXMDJ17rVkLzqOy3s-cg0")
model = genai.GenerativeModel("gemini-1.5-flash")
# client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

app = Flask(__name__)
app.secret_key = "smart_secret"
CORS(app)

# --- FOOLPROOF PATH CONFIGURATION ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Use gemini-2.5-flash for fast text and chat responses
model = genai.GenerativeModel('gemini-2.5-flash')

# ---------------- DATABASE INITIALIZATION ----------------
def get_db():
    return sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)

def init_db():
    con = get_db()
    try:
        cur = con.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, password TEXT,profile_pic TEXT DEFAULT 'default.png')""")
        cur.execute("""CREATE TABLE IF NOT EXISTS face_data(email TEXT PRIMARY KEY, image TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS faculty(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, password TEXT, subject_id TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS admin(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, password TEXT, subject_id TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS materials(id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, uploaded_by TEXT, subject_id TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS videos(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, filename TEXT, uploaded_by TEXT, subject_id TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS attendance(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, date TEXT, status TEXT, subject_id TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS quizzes(id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT, opt1 TEXT, opt2 TEXT, opt3 TEXT, opt4 TEXT, answer TEXT, created_by TEXT, subject_id TEXT)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS quiz_results(id INTEGER PRIMARY KEY AUTOINCREMENT, student_email TEXT, score INTEGER, total INTEGER, date TEXT, subject_id TEXT)""")
        cur.execute("""
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER,
    title TEXT,
    author TEXT,
    price INTEGER,
    contact TEXT,
    condition TEXT,
    image TEXT
)
""")
        tables_to_update = ['faculty', 'admin', 'materials', 'videos', 'quizzes', 'attendance']
        for table in tables_to_update:
            try: cur.execute(f"ALTER TABLE {table} ADD COLUMN subject_id TEXT")
            except sqlite3.OperationalError: pass 
        con.commit()
    finally:
        con.close()

init_db()

# ---------------- HELPER ----------------
def get_temp_image_path(b64_string):
    if ',' in b64_string: b64_string = b64_string.split(',')[1]
    img_data = base64.b64decode(b64_string)
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.jpg')
    temp_file.write(img_data)
    temp_file.close()
    return temp_file.name

# ---------------- AUTHENTICATION ----------------
@app.route("/", methods=["GET", "POST"])
def student_login():
    if request.method == "POST":
        email, password = request.form["email"], request.form["password"]
        con = get_db()
        try:
            cur = con.cursor()
            cur.execute("SELECT * FROM students WHERE email=? AND password=?", (email, password))
            if cur.fetchone():
                session["student"] = email
                return redirect("/student_dashboard")
        finally: con.close()
    return render_template("student_login.html")

@app.route('/upload_book', methods=['POST'])
def upload_book():
    # 1. Safely grab text data from the form using .get()
    title = request.form.get('title')
    author = request.form.get('author')
    subject = request.form.get('subject')
    price = request.form.get('price')
    condition = request.form.get('condition')
    contact = request.form.get('contact')
    
    # 2. Handle the uploaded image
    image_file = request.files.get('book_image')
    image_filename = "default_book.png" # Fallback image
    
    if image_file and image_file.filename != '':
        # Secure the filename to prevent malicious directory traversal
        image_filename = secure_filename(image_file.filename)
        # Save the image to your static/uploads folder
        image_file.save(os.path.join(app.config['UPLOAD_FOLDER'], image_filename))

    # 3. Save the book to the database
    if "student" in session:
        con = get_db()
        try:
            cur = con.cursor()
            cur.execute("SELECT id FROM students WHERE email=?", (session["student"],))
            student_row = cur.fetchone()
            if student_row:
                cur.execute("""INSERT INTO books(student_id, title, author, price, contact, condition, image) 
                              VALUES(?, ?, ?, ?, ?, ?, ?)""", 
                           (student_row[0], title, author, price, contact, condition, image_filename))
                con.commit()
        finally: con.close()
    
    # 4. Redirect the user back to the dashboard so they can see their upload
    return redirect(url_for('student_dashboard'))



@app.route("/student_signup", methods=["GET", "POST"])
def student_signup():
    if request.method == "POST":
        name, email, password = request.form["name"], request.form["email"], request.form["password"]
        con = get_db()
        try:
            cur = con.cursor()
            cur.execute("SELECT * FROM students WHERE email=?", (email,))
            if cur.fetchone(): return "Email already exists.", 400
            cur.execute("INSERT INTO students(name, email, password) VALUES(?, ?, ?)", (name, email, password))
            con.commit()
        finally: con.close()
        session["student"] = email
        return redirect("/student_dashboard")
    return render_template("student_signup.html")

@app.route("/admin", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email, password, subject_id = request.form["email"], request.form["password"], request.form["subject_id"]
        con = get_db()
        try:
            cur = con.cursor()
            cur.execute("SELECT * FROM admin WHERE email=? AND password=?", (email, password))
            if cur.fetchone():
                session["admin"] = email
                session["subject_id"] = subject_id 
                return redirect("/admin_dashboard")
        finally: con.close()
    return render_template("admin_login.html")

@app.route("/admin_signup", methods=["GET", "POST"])
def admin_signup():
    if request.method == "POST":
        name, email, password, subject_id = request.form["name"], request.form["email"], request.form["password"], request.form["subject_id"]
        con = get_db()
        try:
            cur = con.cursor()
            cur.execute("SELECT * FROM admin WHERE email=?", (email,))
            if cur.fetchone(): return "Error: Email already exists.", 400
            cur.execute("INSERT INTO admin(name, email, password, subject_id) VALUES(?, ?, ?, ?)", (name, email, password, subject_id))
            con.commit()
        finally: con.close()
        session["admin"] = email
        session["subject_id"] = subject_id
        return redirect("/admin_dashboard")
    return render_template("admin_signup.html")

# ---------------- DASHBOARDS ----------------
@app.route("/admin_dashboard")
def admin_dashboard():
    if "admin" not in session and "faculty" not in session: return redirect("/admin")
    current_subject = session.get("subject_id")
    
    con = get_db()
    try:
        con.row_factory = sqlite3.Row 
        cur = con.cursor()
        
        cur.execute("SELECT * FROM materials WHERE subject_id=?", (current_subject,))
        materials = cur.fetchall()
        cur.execute("SELECT * FROM videos WHERE subject_id=?", (current_subject,))
        videos = cur.fetchall()

        # GLOBAL STUDENTS (No Manage Button Needed)
        cur.execute("""
            SELECT students.id, students.email, students.name, face_data.image as image_b64 
            FROM students 
            LEFT JOIN face_data ON students.email = face_data.email
        """)
        all_students = cur.fetchall()

        # Fetch only the quiz results that match the logged-in faculty's subject_id
        cur.execute("""
            SELECT s.name as student_name, 'Course Quiz' as quiz_title, qr.score, qr.total 
            FROM quiz_results qr
            JOIN students s ON qr.student_email = s.email
            WHERE qr.subject_id = ?
            ORDER BY qr.id DESC
        """, (current_subject,))
        
        quiz_results = cur.fetchall()
    finally: con.close()

    return render_template("admin_dashboard.html", materials=materials, videos=videos, 
                           all_students=all_students, quiz_results=quiz_results, 
                           current_subject=current_subject)

@app.route("/student_dashboard")
def student_dashboard():
    if "student" not in session: return redirect("/")
    email = session["student"]
    
    con = get_db()
    try:
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        
        cur.execute("SELECT name FROM students WHERE email=?", (email,))
        user_row = cur.fetchone()
        student_name = user_row['name'] if user_row else "Student"

        # Dynamically fetch EVERY active subject across all tables in the database
        cur.execute("""
            SELECT subject_id FROM admin WHERE subject_id IS NOT NULL
            UNION SELECT subject_id FROM materials WHERE subject_id IS NOT NULL
            UNION SELECT subject_id FROM videos WHERE subject_id IS NOT NULL
            UNION SELECT subject_id FROM quizzes WHERE subject_id IS NOT NULL
            UNION SELECT subject_id FROM attendance WHERE subject_id IS NOT NULL
        """)
        subjects = [row['subject_id'] for row in cur.fetchall()]
        
        dashboard_data = []
        for sub_id in subjects:
            cur.execute("SELECT * FROM materials WHERE subject_id=?", (sub_id,))
            mats = cur.fetchall()
            
            cur.execute("SELECT * FROM videos WHERE subject_id=?", (sub_id,))
            vids = cur.fetchall()

            cur.execute("SELECT * FROM quizzes WHERE subject_id=?", (sub_id,))
            subject_quizzes = cur.fetchall()
            
            # Attendance Math for THIS subject
            cur.execute("SELECT COUNT(DISTINCT date) FROM attendance WHERE subject_id=?", (sub_id,))
            total_days = cur.fetchone()[0] or 0
            cur.execute("SELECT COUNT(*) FROM attendance WHERE email=? AND status='Present' AND subject_id=?", (email, sub_id))
            present_days = cur.fetchone()[0] or 0
            percent = int((present_days / total_days) * 100) if total_days > 0 else 0
            
            # Append complete grouped data
            dashboard_data.append({
                "subject": sub_id, 
                "materials": mats, 
                "videos": vids, 
                "quizzes": subject_quizzes,
                "percent": percent
            })
            
        cur.execute("SELECT * FROM quiz_results WHERE student_email=? ORDER BY id DESC", (email,))
        my_quiz_results = cur.fetchall()

    finally: con.close()
    
    return render_template("student_dashboard.html", name=student_name, dashboard_data=dashboard_data, my_quiz_results=my_quiz_results)

@app.route('/dashboard')
def dashboard():
    # Pass the available_books list to your HTML template
    return render_template('dashboard.html', 
                           name=session.get("student") or session.get("admin"),
                           dashboard_data=[],
                           my_quiz_results=[],
                           available_books=[])


# ---------------- ATTENDANCE (GLOBAL FACE RECOGNITION) ----------------
@app.route('/api/verify_attendance', methods=['POST'])
def verify_attendance():
    live_img_path = None
    try:
        data = request.get_json()
        image_data = data.get('image')
        if not image_data: return jsonify({"success": False, "error": "No image data received."}), 400
        
        live_img_path = get_temp_image_path(image_data)
        current_subject = session.get("subject_id")
        
        con = get_db()
        try:
            cur = con.cursor()
            cur.execute("SELECT email, image FROM face_data")
            all_faces = cur.fetchall()
            
            matched_email = None
            for email, db_image_b64 in all_faces:
                db_img_path = None
                try:
                    db_img_path = get_temp_image_path(db_image_b64)
                    result = DeepFace.verify(live_img_path, db_img_path, model_name="VGG-Face", enforce_detection=False)
                    if result.get('verified'):
                        matched_email = email
                        break
                except Exception: continue
                finally:
                    if db_img_path and os.path.exists(db_img_path): os.remove(db_img_path)
            
            if matched_email:
                today = date.today().isoformat()
                cur.execute("SELECT name FROM students WHERE email=?", (matched_email,))
                name = cur.fetchone()[0]
                
                cur.execute("SELECT * FROM attendance WHERE email=? AND date=? AND subject_id=?", (matched_email, today, current_subject))
                if not cur.fetchone():
                    cur.execute("INSERT INTO attendance(email, date, status, subject_id) VALUES(?,?,?,?)", (matched_email, today, "Present", current_subject))
                    con.commit()
                    return jsonify({"success": True, "student_name": name}), 200
                return jsonify({"success": False, "already_marked": True, "student_name": name}), 200
            
            return jsonify({"success": False, "error": "Face not recognized in the global database."}), 200
        finally: con.close()
    except Exception as e: return jsonify({"success": False, "error": str(e)}), 500
    finally:
        if live_img_path and os.path.exists(live_img_path): os.remove(live_img_path)

@app.route('/submit_manual_attendance', methods=['POST'])
def submit_manual_attendance():
    today = str(date.today())
    current_subject = session.get("subject_id")
    con = get_db()
    try:
        cur = con.cursor()
        for key, status in request.form.items():
            if key.startswith('attendance_'):
                email = key.replace('attendance_', '')
                cur.execute("SELECT * FROM attendance WHERE email=? AND date=? AND subject_id=?", (email, today, current_subject))
                if not cur.fetchone():
                    cur.execute("INSERT INTO attendance(email, date, status, subject_id) VALUES(?,?,?,?)", (email, today, status, current_subject))
                else:
                    cur.execute("UPDATE attendance SET status=? WHERE email=? AND date=? AND subject_id=?", (status, email, today, current_subject))
        con.commit()
    finally: con.close()
    return redirect("/admin_dashboard")


# ---------------- UPLOADS & FACULTY QUIZZES ----------------
@app.route("/admin_upload_material", methods=["POST"])
def admin_upload_material():
    file = request.files["file"]
    if file:
        file.save(os.path.join(UPLOAD_FOLDER, secure_filename(file.filename)))
        con = get_db()
        try:
            con.execute("INSERT INTO materials(filename, uploaded_by, subject_id) VALUES(?,?,?)", (file.filename, session.get("admin"), session.get("subject_id")))
            con.commit()
        finally: con.close()
    return redirect("/admin_dashboard")

@app.route("/admin_upload_video", methods=["POST"])
def admin_upload_video():
    file = request.files["video_file"]
    if file:
        file.save(os.path.join(UPLOAD_FOLDER, secure_filename(file.filename)))
        con = get_db()
        try:
            con.execute("INSERT INTO videos(title, filename, uploaded_by, subject_id) VALUES(?,?,?,?)", (request.form["video_title"], file.filename, session.get("admin"), session.get("subject_id")))
            con.commit()
        finally: con.close()
    return redirect("/admin_dashboard")

@app.route('/create_quiz_page')
def create_quiz_page(): return render_template("create_quiz.html", current_subject=session.get("subject_id"))

@app.route('/create_quiz', methods=['POST'])
def create_quiz():
    con = get_db()
    try:
        con.execute("INSERT INTO quizzes (question, opt1, opt2, opt3, opt4, answer, created_by, subject_id) VALUES (?,?,?,?,?,?,?,?)",
                    (request.form['question'], request.form['opt1'], request.form['opt2'], request.form['opt3'], request.form['opt4'], request.form['answer'], session.get('admin'), session.get('subject_id')))
        con.commit()
    finally: con.close()
    return redirect("/admin_dashboard")

@app.route("/student_quiz", methods=["GET", "POST"])
def student_quiz():
    if "student" not in session: return redirect("/")
    email = session["student"]
    subject_filter = request.args.get("subject")
    
    con = get_db()
    try:
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        
        # Filter quizzes by subject if clicked from the dashboard
        if subject_filter:
            cur.execute("SELECT * FROM quizzes WHERE subject_id=?", (subject_filter,))
        else:
            cur.execute("SELECT * FROM quizzes")
        quizzes = cur.fetchall()

        if request.method == "POST":
            # 1. Capture the specific subject_id from the URL
            subject_filter = request.args.get("subject") 
            
            score = 0
            for q in quizzes:
                if request.form.get(str(q['id'])) == q['answer']: 
                    score += 1
            
            # 2. Save the score permanently linked to that specific subject_id
            cur.execute("""
                INSERT INTO quiz_results (student_email, score, total, date, subject_id) 
                VALUES (?, ?, ?, ?, ?)
            """, (email, score, len(quizzes), str(date.today()), subject_filter))
            con.commit()
            
            return redirect("/student_dashboard")
    finally: con.close()
    return render_template("student_quiz.html", quizzes=quizzes, subject_filter=subject_filter)



# Configure the folder where your files will be stored
# app.root_path ensures it finds the folder relative to your app.py file
# app.config['DOWNLOAD_FOLDER'] = os.path.join(app.root_path, 'static', 'downloads')

# @app.route('/download/<path:filename>')
# def download_file(filename):
#     """
#     Securely serves files to the user for download.
#     """
#     try:
#         # as_attachment=True forces the browser to trigger a download
#         return send_from_directory(
#             app.config['DOWNLOAD_FOLDER'], 
#             filename, 
#             as_attachment=True
#         )
#     except FileNotFoundError:
#         # Returns a standard 404 error if the file is missing
#         abort(404)


# ==========================================
# 🤖 GEMINI AI FEATURES
# ==========================================
@app.route("/ai_quiz")
def ai_quiz():
    return render_template("ai_quiz.html")

# @app.route('/upload_book', methods=['POST'])
# def upload_book():
#     # .get() prevents BadRequestKeyError from crashing the app
#     title = request.form.get('title')
#     author = request.form.get('author')
#     subject = request.form.get('subject')
#     price = request.form.get('price')
#     condition = request.form.get('condition')
#     contact = request.form.get('contact')
    
#     # Use request.files.get() for images/files
#     image = request.files.get('image')

#     # Basic validation to ensure the required fields aren't empty
#     if not condition:
#         return "Error: Condition is required", 400
    
#     if not image or image.filename == '':
#         return "Error: Image is required", 400

#     # ... proceed with saving the image and database entry ...

#     image_path = os.path.join(app.config["UPLOAD_FOLDER"], image.filename)
#     image.save(image_path)

#     # Here you can store data in database
#     print(title, author, price, condition, contact, image.filename)

#     return jsonify({"message": "Book uploaded successfully!"})

@app.route("/api/chat", methods=["POST"])
def chat():
    try:
        user_message = request.json.get("message")

        prompt = f"""
        You are an AI Tutor for rural engineering students.
        Explain clearly step-by-step.
        Use simple language.
        Give examples when needed.

        Student Question:
        {user_message}
        """

        response = model.generate_content(prompt)

        return jsonify({"response": response.text})

    except Exception as e:
        print("ERROR:", e)
        return jsonify({"response": "Server error occurred."}), 500
    
@app.route("/generate_ai_quiz", methods=["POST"])
def generate_ai_quiz():
    try:
        topic = request.json.get("topic")

        prompt = f"""
        Generate as many as multiple choice questions on {topic}.
        Format:

        Q1. Question
        A) Option
        B) Option
        C) Option
        D) Option
        Ask them whether they need answers after all questions are generated. If they say yes, provide correct options in format:
        Answer: CorrectLetter
        """

        response = model.generate_content(prompt)

        return jsonify({
            "quiz_html": f"<pre>{response.text}</pre>"
        })

    except Exception as e:
        print("QUIZ ERROR:", e)
        return jsonify({"quiz_html": "Error generating quiz"}), 500


# ---------------- MISC ----------------
@app.route("/save_face", methods=["POST"])
def save_face():
    data = request.json
    con = get_db()
    try:
        con.execute("INSERT OR REPLACE INTO face_data(email, image) VALUES(?, ?)", (data['email'], data['image']))
        con.commit()
        return jsonify({"status": "success"})
    except Exception as e: return jsonify({"status": "error", "message": str(e)}), 500
    finally: con.close()

@app.route("/meeting")
def meeting(): return render_template("meeting.html", name=session.get("admin") or session.get("student"))

@app.route("/download/<filename>")
def download(filename): return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)

@app.route("/logout")
def logout(): session.clear(); return redirect("/")

@app.route("/delete_student/<int:id>", methods=["POST"])
def delete_student(id): 
    con = get_db()
    try:
        cur = con.cursor()
        cur.execute("SELECT email FROM students WHERE id=?",(id,))
        email_row = cur.fetchone()
        if email_row:
            cur.execute("DELETE FROM students WHERE id=?",(id,))
            cur.execute("DELETE FROM face_data WHERE email=?",(email_row[0],))
            con.commit()
    finally: con.close()
    return redirect("/admin_dashboard")

@app.route("/delete_material/<int:id>", methods=["POST"])
def delete_material(id): 
    con = get_db()
    try:
        con.execute("DELETE FROM materials WHERE id=?",(id,))
        con.commit()
    finally: con.close()
    return redirect("/admin_dashboard")

@app.route("/delete_video/<int:id>", methods=["POST"])
def delete_video(id): 
    con = get_db()
    try:
        con.execute("DELETE FROM videos WHERE id=?",(id,))
        con.commit()
    finally: con.close()
    return redirect("/admin_dashboard")

# @app.route('/')
# def dashboard():
#     # Renders your main dashboard HTML
#     # (Pass your dashboard_data and name variables here)
#     return render_template('dashboard.html', name="Student")

if __name__ == "__main__":
    app.run(debug=True)