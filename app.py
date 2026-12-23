import os, re, json, secrets, random
from datetime import datetime, timedelta
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, jsonify, send_from_directory
import pymysql
from pymysql.cursors import DictCursor
from dotenv import load_dotenv
load_dotenv()

try:
    import fitz
except ImportError:
    fitz = None

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv('SECRET_KEY', 'change-this-secret-before-deployment'),
    # Prefer Vercel MYSQL_* variables; keep DB_* fallbacks for local .env compatibility.
    MYSQL_HOST=os.getenv('MYSQL_HOST') or os.getenv('DB_HOST', 'localhost'),
    MYSQL_PORT=int(os.getenv('MYSQL_PORT') or os.getenv('DB_PORT', 3306)),
    MYSQL_USER=os.getenv('MYSQL_USER') or os.getenv('DB_USER', 'root'),
    MYSQL_PASSWORD=os.getenv('MYSQL_PASSWORD') or os.getenv('DB_PASSWORD', ''),
    MYSQL_DB=os.getenv('MYSQL_DB') or os.getenv('DB_NAME', 'intelligent_resume_screening'),
    MYSQL_SSL_CA=os.getenv(
        'MYSQL_SSL_CA',
        os.path.join(app.root_path, 'certs', 'isrgrootx1.pem')
    ),
    UPLOAD_FOLDER=os.path.join(app.root_path, 'uploads'), MAX_CONTENT_LENGTH=5*1024*1024,
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax'
)
import os

# Configure upload directory for local and Vercel environments
if os.environ.get("VERCEL"):
    UPLOAD_FOLDER = "/tmp/uploads"
else:
    UPLOAD_FOLDER = os.path.join(
        app.root_path, "uploads"
    )

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
class _MySQLCompat:
    @property
    def connection(self):
        from flask import g
        if 'db_conn' not in g:
            db_host = app.config['MYSQL_HOST']
            connect_args = {
                'host': db_host,
                'port': app.config['MYSQL_PORT'],
                'user': app.config['MYSQL_USER'],
                'password': app.config['MYSQL_PASSWORD'],
                'database': app.config['MYSQL_DB'],
                'charset': 'utf8mb4',
                'cursorclass': DictCursor,
                'autocommit': False,
                'connect_timeout': 10,
                'read_timeout': 30,
                'write_timeout': 30,
            }

            # TiDB Cloud public endpoints require TLS certificate verification.
            if db_host and db_host.lower() not in ('localhost', '127.0.0.1'):
                ca_file = app.config['MYSQL_SSL_CA']
                if not os.path.isfile(ca_file):
                    raise RuntimeError(
                        f'TiDB CA certificate not found at {ca_file}. '
                        'Deploy certs/isrgrootx1.pem with the application.'
                    )
                connect_args['ssl'] = {'ca': ca_file}

            g.db_conn = pymysql.connect(**connect_args)
        return g.db_conn
mysql = _MySQLCompat()

@app.teardown_appcontext
def close_db(error=None):
    from flask import g
    conn = g.pop('db_conn', None)
    if conn is not None:
        if error: conn.rollback()
        conn.close()

SCHEMA = [
"""CREATE TABLE IF NOT EXISTS users (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(120) NOT NULL, email VARCHAR(190) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL, role ENUM('recruiter','candidate') NOT NULL, phone VARCHAR(30), company VARCHAR(160), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
"""CREATE TABLE IF NOT EXISTS jobs (id INT AUTO_INCREMENT PRIMARY KEY, recruiter_id INT NOT NULL, title VARCHAR(160) NOT NULL, department VARCHAR(120) NOT NULL, description TEXT NOT NULL, qualification VARCHAR(160), experience VARCHAR(80), skills TEXT NOT NULL, deadline DATE, openings INT DEFAULT 1, resume_weight INT DEFAULT 40, aptitude_weight INT DEFAULT 25, technical_weight INT DEFAULT 35, active TINYINT(1) DEFAULT 1, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(recruiter_id) REFERENCES users(id))""",
"""CREATE TABLE IF NOT EXISTS applications (id INT AUTO_INCREMENT PRIMARY KEY, job_id INT NOT NULL, candidate_id INT NOT NULL, resume_file VARCHAR(255) NOT NULL, resume_text LONGTEXT, resume_score DECIMAL(5,2) DEFAULT 0, resume_analysis LONGTEXT, aptitude_score DECIMAL(5,2) DEFAULT 0, technical_score DECIMAL(5,2) DEFAULT 0, final_score DECIMAL(5,2) DEFAULT 0, status VARCHAR(40) DEFAULT 'Applied', applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE KEY uq_application(job_id,candidate_id), FOREIGN KEY(job_id) REFERENCES jobs(id), FOREIGN KEY(candidate_id) REFERENCES users(id))""",
"""CREATE TABLE IF NOT EXISTS questions (id INT AUTO_INCREMENT PRIMARY KEY, job_id INT NULL, stage ENUM('aptitude','technical') NOT NULL, question TEXT NOT NULL, options_json JSON, answer_key VARCHAR(255), explanation TEXT, marks INT DEFAULT 5, FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE)""",
"""CREATE TABLE IF NOT EXISTS assessments (id INT AUTO_INCREMENT PRIMARY KEY, application_id INT NOT NULL, stage ENUM('aptitude','technical') NOT NULL, answers_json LONGTEXT, score DECIMAL(5,2) DEFAULT 0, total_marks INT DEFAULT 0, violations INT DEFAULT 0, submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE KEY uq_assessment(application_id,stage), FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE)""",
"""CREATE TABLE IF NOT EXISTS interviews (id INT AUTO_INCREMENT PRIMARY KEY, application_id INT NOT NULL, recruiter_id INT NOT NULL, candidate_id INT NOT NULL, scheduled_at DATETIME NOT NULL, duration_minutes INT DEFAULT 30, mode ENUM('Online','In-person') DEFAULT 'Online', meeting_link VARCHAR(500), location VARCHAR(255), notes TEXT, status ENUM('Scheduled','Completed','Cancelled') DEFAULT 'Scheduled', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE, FOREIGN KEY(recruiter_id) REFERENCES users(id), FOREIGN KEY(candidate_id) REFERENCES users(id))"""
]

APTITUDE = [
('A train 150 metres long travels at 54 km/h. How long does it take to cross a 350-metre platform?',['25 seconds','30 seconds','33.3 seconds','40 seconds'],'C'),
('What is 20% of 450?',['45','90','100','120'],'B'),('If 5 workers finish a task in 12 days, how many days will 10 workers take at the same rate?',['3','6','10','24'],'B'),
('Find the next number: 2, 6, 12, 20, 30, ...',['36','40','42','44'],'C'),('A product costs ₹800 after a 20% discount. What was its marked price?',['₹900','₹960','₹1,000','₹1,200'],'C'),
('The average of 12, 18 and 24 is:',['16','18','20','22'],'B'),('A number increased by 25% becomes 100. Find the number.',['70','75','80','85'],'C'),
('A car covers 180 km in 3 hours. Its average speed is:',['50 km/h','55 km/h','60 km/h','65 km/h'],'C'),('What is the probability of getting an even number on a fair die?',['1/6','1/3','1/2','2/3'],'C'),
('If x + 7 = 19, x equals:',['10','11','12','13'],'C'),('Simplify 3:5 when total is 64. First share?',['20','24','30','40'],'B'),('15% of a number is 45. The number is:',['250','275','300','325'],'C'),
('Which is the odd one out?',['4','9','16','27'],'D'),('A shopkeeper buys for ₹500 and sells for ₹600. Profit percentage?',['10%','15%','20%','25%'],'C'),
('What is the median of 3, 7, 8, 10, 12?',['7','8','9','10'],'B'),('If 2x = 3y and y = 8, x is:',['8','10','12','16'],'C'),
('A clock gains 5 minutes every hour. Gain in 6 hours?',['20 min','25 min','30 min','35 min'],'C'),('Complete: 1, 4, 9, 16, ...',['20','24','25','36'],'C'),
('A can complete work in 10 days, B in 15 days. Together they take:',['5 days','6 days','8 days','12 days'],'B'),('What is 0.75 as a fraction?',['1/2','2/3','3/4','4/5'],'C')]
TECH = [
('Which Python structure stores unique values?',['List','Tuple','Set','Dictionary'],'C'),('Which SQL clause filters grouped records?',['WHERE','ORDER BY','HAVING','LIMIT'],'C'),
('What is the time complexity of binary search?',['O(n)','O(log n)','O(n²)','O(1)'],'B'),('Which HTTP method is typically used to create a resource?',['GET','POST','TRACE','HEAD'],'B'),
('Which data structure follows FIFO?',['Stack','Queue','Tree','Heap'],'B'),('In Python, which keyword defines a function?',['func','define','def','function'],'C'),
('Which SQL command changes existing rows?',['ALTER','UPDATE','CREATE','DROP'],'B'),('What does API stand for?',['Application Programming Interface','Applied Program Internet','Advanced Protocol Integration','Application Process Input'],'A'),
('Which normal form removes partial dependency?',['1NF','2NF','3NF','BCNF'],'B'),('Which Git command creates a new branch?',['git clone','git branch','git merge','git pull'],'B')]

def db_exec(sql, params=(), one=False, all_rows=False, commit=False):
    cur = mysql.connection.cursor()
    cur.execute(sql, params)
    result = cur.fetchone() if one else (cur.fetchall() if all_rows else None)
    if commit: mysql.connection.commit()
    cur.close(); return result

def login_required(role=None):
    def deco(fn):
        @wraps(fn)
        def wrapped(*a, **kw):
            if not session.get('user_id'): return redirect(url_for('login'))
            if role and session.get('role') != role: abort(403)
            return fn(*a, **kw)
        return wrapped
    return deco

def resume_text(path):
    if not fitz: return ''
    doc = fitz.open(path); return '\n'.join(p.get_text() for p in doc)[:100000]

def _norm_text(value):
    value = (value or '').lower()
    value = value.replace('c++', 'cplusplus').replace('c#', 'csharp')
    return re.sub(r'[^a-z0-9+#.\s-]', ' ', value)

def _contains_term(body, term):
    term = (term or '').strip().lower()
    if not term:
        return False
    aliases = {
        'js': ['javascript'], 'javascript': ['js'],
        'py': ['python'], 'python': ['py'],
        'ms excel': ['excel'], 'powerbi': ['power bi'],
        'c++': ['cplusplus'], 'c#': ['csharp'],
        'java basic': ['java'], 'salesforce crm': ['salesforce', 'crm'],
    }
    candidates = [term] + aliases.get(term, [])
    for candidate in candidates:
        candidate = candidate.replace('c++', 'cplusplus').replace('c#', 'csharp')
        if re.search(r'(?<![a-z0-9])' + re.escape(candidate) + r'(?![a-z0-9])', body):
            return True
    return False

def _experience_years(value):
    value = (value or '').lower()
    # Read explicit year/month durations from a resume; do not infer age or graduation year.
    years = [float(x) for x in re.findall(r'(\d+(?:\.\d+)?)\s*(?:years?|yrs?)', value)]
    months = [float(x) for x in re.findall(r'(\d+(?:\.\d+)?)\s*months?', value)]
    return max(years + [m / 12 for m in months] + [0.0])

def _required_experience_range(value):
    value = (value or '').lower()
    nums = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', value)]
    if not nums:
        return (0.0, None)
    if len(nums) >= 2:
        return (nums[0], nums[1])
    return (nums[0], None)

def score_resume(text, job):
    """
    Explainable resume score:
      skills 50%, qualification 20%, experience 15%, projects/relevant keywords 15%.
    Returns a percentage and a breakdown suitable for recruiter review.
    """
    raw = text or ''
    body = _norm_text(raw)
    required = [s.strip() for s in (job.get('skills') or '').split(',') if s.strip()]
    matched = [s for s in required if _contains_term(body, s)]
    missing = [s for s in required if s not in matched]
    skills_score = (100.0 * len(matched) / len(required)) if required else 0.0

    qualification = (job.get('qualification') or '').strip()
    qualification_score = 0.0
    if qualification:
        q = _norm_text(qualification)
        q_tokens = [t for t in re.findall(r'[a-z0-9]+', q) if len(t) > 2 and t not in {'degree', 'qualification', 'required'}]
        # Common equivalent education wording.
        aliases = {
            'bachelor': ['b.tech', 'b.e', 'bachelor', 'undergraduate'],
            'btech': ['b.tech', 'b.e', 'bachelor'],
            'b.e': ['b.tech', 'b.e', 'bachelor'],
            'master': ['m.tech', 'm.e', 'master', 'postgraduate'],
            'diploma': ['diploma'],
            '12th': ['hsc', 'higher secondary', '12th'],
            '10th': ['ssc', 'secondary', '10th'],
        }
        checks = []
        for token in q_tokens:
            variants = aliases.get(token, [token])
            checks.append(any(_contains_term(body, v) for v in variants))
        qualification_score = 100.0 if not checks else 100.0 * sum(checks) / len(checks)
    else:
        qualification_score = 100.0

    exp_req = (job.get('experience') or '').strip()
    min_years, max_years = _required_experience_range(exp_req)
    candidate_years = _experience_years(raw)
    if not exp_req or min_years == 0:
        experience_score = 100.0
    elif candidate_years >= min_years:
        experience_score = 100.0
    elif min_years > 0:
        experience_score = min(100.0, candidate_years / min_years * 100.0)
    else:
        experience_score = 100.0

    # Compare job-description terms with resume, excluding generic filler.
    stop = set('the and for with from that this have will your are our you candidate role job work looking required should good ability experience skills knowledge team'.split())
    desc_tokens = []
    for token in re.findall(r'[a-z][a-z0-9+#.]{2,}', _norm_text(job.get('description') or '')):
        if token not in stop and token not in desc_tokens:
            desc_tokens.append(token)
    # Prefer terms that are not already counted as required skills.
    desc_tokens = [t for t in desc_tokens if not any(t in s.lower() for s in required)][:30]
    project_tokens = []
    for token in re.findall(r'[a-z][a-z0-9+#.]{2,}', body):
        if token not in stop and token not in project_tokens:
            project_tokens.append(token)
    relevant = [t for t in desc_tokens if _contains_term(body, t)]
    project_score = 100.0 if not desc_tokens else 100.0 * len(relevant) / len(desc_tokens)

    overall = round(
        skills_score * 0.50 +
        qualification_score * 0.20 +
        experience_score * 0.15 +
        project_score * 0.15, 2
    )
    analysis = {
        'method': 'weighted_resume_v1',
        'weights': {'skills': 50, 'qualification': 20, 'experience': 15, 'projects_keywords': 15},
        'components': {
            'skills': round(skills_score, 2),
            'qualification': round(qualification_score, 2),
            'experience': round(experience_score, 2),
            'projects_keywords': round(project_score, 2)
        },
        'matched_skills': matched,
        'missing_skills': missing,
        'required_skills': required,
        'candidate_experience_years_detected': round(candidate_years, 2),
        'relevant_keywords': relevant,
        'unmatched_keywords': [t for t in desc_tokens if t not in relevant]
    }
    return overall, analysis

def generate_ai_questions(stage, job, count):
    """Generate a fresh MCQ set using Gemini when GEMINI_API_KEY is configured."""
    api_key = os.getenv('GEMINI_API_KEY', '').strip()
    if not api_key:
        return None
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        skills = job.get('skills') or ''
        prompt = f"""Create exactly {count} original multiple-choice {stage} assessment questions for job designation: {job.get('title','')}.
Required skills: {skills}
Job description: {(job.get('description') or '')[:2500]}
Return ONLY valid JSON: an array of objects with keys question, options (exactly 4 strings), answer_key (A/B/C/D), explanation.
Questions must be unambiguous, varied, role-relevant, and have exactly one correct answer.
For aptitude, assess numerical, logical and verbal reasoning. For technical, assess the listed job skills.
Do not repeat generic textbook questions. Do not include markdown fences."""
        response = client.models.generate_content(model=os.getenv('GEMINI_MODEL','gemini-2.0-flash'), contents=prompt)
        raw = (response.text or '').strip()
        raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I)
        data = json.loads(raw)
        valid = []
        for item in data:
            opts = item.get('options') or []
            key = str(item.get('answer_key','')).upper()
            if item.get('question') and len(opts)==4 and key in ('A','B','C','D'):
                valid.append({'question':str(item['question'])[:1500], 'options':[str(x)[:500] for x in opts],
                              'answer_key':key, 'explanation':str(item.get('explanation',''))[:1000]})
        return valid[:count] if len(valid)>=count else None
    except Exception as exc:
        app.logger.warning("AI question generation unavailable; using randomized bank: %s", exc)
        return None

def create_question_set(stage, job, count):
    generated = generate_ai_questions(stage, job, count)
    if generated:
        for item in generated:
            db_exec("INSERT INTO questions(job_id,stage,question,options_json,answer_key,explanation,marks) VALUES(%s,%s,%s,%s,%s,%s,5)",
                    (job['id'], stage, item['question'], json.dumps(item['options']), item['answer_key'], item['explanation']), commit=True)
        rows = db_exec("SELECT * FROM questions WHERE job_id=%s AND stage=%s ORDER BY id DESC LIMIT %s",
                       (job['id'],stage,count), all_rows=True)
        return list(reversed(rows)), 'AI-generated'
    bank = APTITUDE if stage=='aptitude' else TECH
    picked = random.sample(bank, min(count,len(bank)))
    result=[]
    for q,opts,key in picked:
        cur_id = db_exec("INSERT INTO questions(job_id,stage,question,options_json,answer_key,marks) VALUES(NULL,%s,%s,%s,%s,5)",
                         (stage,q,json.dumps(opts),key), commit=True)
        # Fetch by latest inserted ID on this connection.
        result.append(db_exec("SELECT * FROM questions WHERE stage=%s AND question=%s AND answer_key=%s ORDER BY id DESC LIMIT 1",
                              (stage,q,key), one=True))
    return result, 'randomized fallback'

def get_app(app_id):
    return db_exec("SELECT a.*, j.title,j.skills,j.description,j.qualification,j.experience,j.recruiter_id,j.resume_weight,j.aptitude_weight,j.technical_weight,u.name candidate_name,u.email candidate_email FROM applications a JOIN jobs j ON j.id=a.job_id JOIN users u ON u.id=a.candidate_id WHERE a.id=%s", (app_id,), one=True)

def recalc(app_id):
    a = get_app(app_id)
    if a:
        final = float(a['resume_score'] or 0)*float(a['resume_weight'])/100 + float(a['aptitude_score'] or 0)*float(a['aptitude_weight'])/100 + float(a['technical_score'] or 0)*float(a['technical_weight'])/100
        db_exec("UPDATE applications SET final_score=%s WHERE id=%s", (round(final,2),app_id), commit=True)

@app.route('/')
def index():
    # Open the login screen directly; skip the public marketing/landing page.
    if session.get('user_id'):
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method=='POST':
        name=request.form.get('name','').strip(); email=request.form.get('email','').strip().lower(); password=request.form.get('password',''); role=request.form.get('role','candidate')
        phone = request.form.get('phone', '').strip()
        company = request.form.get('company', '').strip() if role == 'recruiter' else None
        company_website = request.form.get('company_website', '').strip() if role == 'recruiter' else None
        industry = request.form.get('industry', '').strip() if role == 'recruiter' else None
        company_size = request.form.get('company_size', '').strip() if role == 'recruiter' else None
        company_location = request.form.get('company_location', '').strip() if role == 'recruiter' else None
        designation = request.form.get('designation', '').strip() if role == 'recruiter' else None
        recruiter_fields = (company, industry, company_size, company_location, designation)
        if role not in ('candidate','recruiter') or not name or not email or len(password)<8:
            flash('Enter valid details. Password must be at least 8 characters.','danger')
        elif role == 'recruiter' and not all(recruiter_fields):
            flash('Please complete all required company and recruiter details.','danger')
        else:
            try:
                db_exec("""INSERT INTO users
                    (name,email,password_hash,role,phone,company,company_website,industry,company_size,company_location,designation)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (name,email,generate_password_hash(password),role,phone,company,company_website,
                     industry,company_size,company_location,designation),commit=True)
                flash('Account created. Please sign in.','success'); return redirect(url_for('login'))
            except Exception:
                mysql.connection.rollback()
                app.logger.exception('Registration failed')
                flash('Email already registered or registration failed.','danger')
    return render_template('auth.html', mode='register')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method=='POST':
        u=db_exec("SELECT * FROM users WHERE email=%s",(request.form.get('email','').lower(),),one=True)
        if u and check_password_hash(u['password_hash'],request.form.get('password','')) and u['role']==request.form.get('role'):
            session.clear(); session.update(user_id=u['id'],name=u['name'],role=u['role']); return redirect(url_for('dashboard'))
        flash('Invalid credentials or account type.','danger')
    return render_template('auth.html',mode='login')

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('index'))

@app.route('/dashboard')
@login_required()
def dashboard():
    uid = session['user_id']

    if session['role'] == 'recruiter':
        stats = db_exec(
            """SELECT COUNT(*) jobs,
            (SELECT COUNT(*) FROM applications a
             JOIN jobs j ON j.id=a.job_id
             WHERE j.recruiter_id=%s) applicants,
            (SELECT COUNT(*) FROM assessments x
             JOIN applications a ON a.id=x.application_id
             JOIN jobs j ON j.id=a.job_id
             WHERE j.recruiter_id=%s) assessments
             FROM jobs WHERE recruiter_id=%s""",
            (uid, uid, uid), one=True
        )

        jobs = db_exec(
            """SELECT j.*, COUNT(a.id) applicants
            FROM jobs j
            LEFT JOIN applications a ON a.job_id=j.id
            WHERE j.recruiter_id=%s
            GROUP BY j.id ORDER BY j.created_at DESC""",
            (uid,), all_rows=True
        )

        recent = db_exec(
            """SELECT a.id, a.final_score, a.status,
            u.name candidate_name, j.title
            FROM applications a
            JOIN users u ON u.id=a.candidate_id
            JOIN jobs j ON j.id=a.job_id
            WHERE j.recruiter_id=%s
            ORDER BY a.applied_at DESC LIMIT 8""",
            (uid,), all_rows=True
        )

        recruiter = db_exec(
            """SELECT company, company_website, industry,
            company_size, company_location, designation
            FROM users WHERE id=%s""",
            (uid,), one=True
        )

        return render_template(
            'recruiter_dashboard.html',
            stats=stats,
            jobs=jobs,
            recent=recent,
            recruiter=recruiter
        )

    stats = db_exec(
        """SELECT COUNT(*) applications,
        SUM(status='Shortlisted') shortlisted
        FROM applications WHERE candidate_id=%s""",
        (uid,), one=True
    )

    apps = db_exec(
        """SELECT a.*, j.title, j.department
        FROM applications a
        JOIN jobs j ON j.id=a.job_id
        WHERE a.candidate_id=%s
        ORDER BY a.applied_at DESC""",
        (uid,), all_rows=True
    )

    jobs = db_exec(
        """SELECT j.*, u.company
        FROM jobs j
        JOIN users u ON u.id=j.recruiter_id
        WHERE j.active=1
        AND (j.deadline IS NULL OR j.deadline>=CURDATE())
        ORDER BY j.created_at DESC LIMIT 6""",
        all_rows=True
    )

    return render_template(
        'candidate_dashboard.html',
        stats=stats,
        apps=apps,
        jobs=jobs
    )



@app.route('/recruiter/company-profile', methods=['GET', 'POST'])
@login_required('recruiter')
def edit_company_profile():
    uid = session['user_id']

    if request.method == 'POST':
        company = request.form.get('company', '').strip()
        company_website = request.form.get('company_website', '').strip()
        industry = request.form.get('industry', '').strip()
        company_size = request.form.get('company_size', '').strip()
        company_location = request.form.get('company_location', '').strip()
        designation = request.form.get('designation', '').strip()

        if not all([company, industry, company_size, company_location, designation]):
            flash('Please complete all required company profile fields.', 'danger')
        elif company_website and not re.match(r'^https?://', company_website, re.I):
            flash('Company website must start with http:// or https://.', 'danger')
        else:
            db_exec(
                """UPDATE users
                   SET company=%s, company_website=%s, industry=%s,
                       company_size=%s, company_location=%s, designation=%s
                   WHERE id=%s AND role='recruiter'""",
                (company, company_website or None, industry, company_size,
                 company_location, designation, uid),
                commit=True
            )
            flash('Company profile updated successfully.', 'success')
            return redirect(url_for('dashboard'))

    recruiter = db_exec(
        """SELECT company, company_website, industry, company_size,
                  company_location, designation
           FROM users WHERE id=%s AND role='recruiter'""",
        (uid,), one=True
    )
    if not recruiter:
        abort(404)

    return render_template('edit_company_profile.html', recruiter=recruiter)

@app.route('/jobs')
@login_required()
def jobs():
    if session['role']=='recruiter': rows=db_exec("SELECT j.*,COUNT(a.id) applicants FROM jobs j LEFT JOIN applications a ON a.job_id=j.id WHERE recruiter_id=%s GROUP BY j.id ORDER BY created_at DESC",(session['user_id'],),all_rows=True)
    else: rows=db_exec("SELECT j.*,u.company FROM jobs j JOIN users u ON u.id=j.recruiter_id WHERE active=1 ORDER BY created_at DESC",all_rows=True)
    return render_template('jobs.html',jobs=rows)

@app.route('/jobs/new',methods=['GET','POST'])
@login_required('recruiter')
def create_job():
    if request.method=='POST':
        rw,aw,tw=40,25,35
        if sum((rw,aw,tw))!=100: flash('Assessment weights must total 100%.','danger')
        else:
            db_exec("INSERT INTO jobs(recruiter_id,title,department,description,qualification,experience,skills,deadline,openings,resume_weight,aptitude_weight,technical_weight) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",(session['user_id'],request.form['title'],request.form['department'],request.form['description'],request.form.get('qualification'),request.form.get('experience'),request.form['skills'],request.form.get('deadline') or None,int(request.form.get('openings',1)),rw,aw,tw),commit=True)
            flash('Job published successfully.','success'); return redirect(url_for('jobs'))
    return render_template('job_form.html')

@app.route('/jobs/<int:job_id>')
@login_required()
def job_detail(job_id):
    job=db_exec("SELECT j.*,u.company FROM jobs j JOIN users u ON u.id=j.recruiter_id WHERE j.id=%s",(job_id,),one=True)
    if not job: abort(404)
    applied=db_exec("SELECT id FROM applications WHERE job_id=%s AND candidate_id=%s",(job_id,session['user_id']),one=True) if session['role']=='candidate' else None
    return render_template('job_detail.html',job=job,applied=bool(applied))

@app.route('/jobs/<int:job_id>/apply',methods=['POST'])
@login_required('candidate')
def apply_job(job_id):
    job=db_exec("SELECT * FROM jobs WHERE id=%s AND active=1",(job_id,),one=True)
    f=request.files.get('resume')
    if not job or not f or not f.filename.lower().endswith('.pdf'): flash('Please upload a PDF resume.','danger'); return redirect(url_for('job_detail',job_id=job_id))
    filename=f"{session['user_id']}_{job_id}_{secrets.token_hex(5)}.pdf"; path=os.path.join(app.config['UPLOAD_FOLDER'],secure_filename(filename)); f.save(path)
    text=resume_text(path); score, analysis=score_resume(text,job)
    try:
        db_exec("INSERT INTO applications(job_id,candidate_id,resume_file,resume_text,resume_score,resume_analysis) VALUES(%s,%s,%s,%s,%s,%s)",(job_id,session['user_id'],filename,text,score,json.dumps(analysis)),commit=True)
        flash(f'Application submitted. Initial resume match: {score:.1f}%.','success')
    except Exception: mysql.connection.rollback(); os.remove(path); flash('You have already applied or the application failed.','danger')
    return redirect(url_for('dashboard'))

@app.route('/applications/<int:app_id>')
@login_required()
def application_detail(app_id):
    a=get_app(app_id)
    if not a or (session['role']=='candidate' and a['candidate_id']!=session['user_id']) or (session['role']=='recruiter' and a['recruiter_id']!=session['user_id']): abort(404)
    assessments=db_exec("SELECT * FROM assessments WHERE application_id=%s",(app_id,),all_rows=True)
    analysis = {}
    try:
        analysis = json.loads(a.get('resume_analysis') or '{}')
    except (TypeError, ValueError):
        analysis = {}
    interview_rows = db_exec("SELECT * FROM interviews WHERE application_id=%s ORDER BY scheduled_at DESC",(app_id,),all_rows=True)
    return render_template('application_detail.html',a=a,assessments=assessments,analysis=analysis,interviews=interview_rows)

@app.route('/applications/<int:app_id>/interview', methods=['POST'])
@login_required('recruiter')
def schedule_interview(app_id):
    a = get_app(app_id)
    if not a or a['recruiter_id'] != session['user_id']:
        abort(404)
    if a['status'] not in ('Shortlisted','Recommended','Hired'):
        flash('Shortlist or recommend the candidate before scheduling an interview.', 'warning')
        return redirect(url_for('application_detail', app_id=app_id))
    try:
        scheduled_at = datetime.strptime(request.form.get('scheduled_at',''), '%Y-%m-%dT%H:%M')
        if scheduled_at <= datetime.now():
            raise ValueError('Interview time must be in the future.')
        mode = request.form.get('mode','Online')
        if mode not in ('Online','In-person'):
            mode = 'Online'
        db_exec("""INSERT INTO interviews(application_id,recruiter_id,candidate_id,scheduled_at,duration_minutes,mode,meeting_link,location,notes)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (app_id,session['user_id'],a['candidate_id'],scheduled_at,
                 max(15,min(180,int(request.form.get('duration_minutes',30)))),mode,
                 request.form.get('meeting_link','').strip(),request.form.get('location','').strip(),
                 request.form.get('notes','').strip()), commit=True)
        flash('Interview scheduled and added to the candidate’s interview list.', 'success')
    except ValueError as exc:
        flash(str(exc) or 'Please enter a valid future interview date and time.', 'danger')
    return redirect(url_for('application_detail', app_id=app_id))

@app.route('/interviews')
@login_required()
def interviews():
    if session['role']=='recruiter':
        rows=db_exec("""SELECT i.*,u.name candidate_name,u.email candidate_email,j.title
                        FROM interviews i JOIN applications a ON a.id=i.application_id
                        JOIN users u ON u.id=i.candidate_id JOIN jobs j ON j.id=a.job_id
                        WHERE i.recruiter_id=%s ORDER BY i.scheduled_at""",(session['user_id'],),all_rows=True)
    else:
        rows=db_exec("""SELECT i.*,u.name recruiter_name,j.title
                        FROM interviews i JOIN applications a ON a.id=i.application_id
                        JOIN users u ON u.id=i.recruiter_id JOIN jobs j ON j.id=a.job_id
                        WHERE i.candidate_id=%s ORDER BY i.scheduled_at""",(session['user_id'],),all_rows=True)
    return render_template('interviews.html', interviews=rows)

@app.route('/help')
def help_page():
    return render_template('help.html')

@app.route('/forgot-password', methods=['GET','POST'])
def forgot_password():
    if request.method=='POST':
        flash('For account security, contact your recruiter or platform administrator to reset your password. Email-based reset will be enabled after SMTP is configured.', 'info')
    return render_template('forgot_password.html')

@app.route('/recruiter/applications')
@login_required('recruiter')
def recruiter_applications():
    rows=db_exec("SELECT a.*,u.name candidate_name,u.email,j.title FROM applications a JOIN users u ON u.id=a.candidate_id JOIN jobs j ON j.id=a.job_id WHERE j.recruiter_id=%s ORDER BY a.final_score DESC,a.applied_at",(session['user_id'],),all_rows=True)
    return render_template('ranking.html',rows=rows)

@app.route('/applications/<int:app_id>/status',methods=['POST'])
@login_required('recruiter')
def update_status(app_id):
    a=get_app(app_id)
    if not a or a['recruiter_id']!=session['user_id']: abort(404)
    status=request.form.get('status')
    if status not in ('In Review','Shortlisted','Rejected','Recommended','Hired'): abort(400)
    db_exec("UPDATE applications SET status=%s WHERE id=%s",(status,app_id),commit=True); flash('Candidate status updated.','success'); return redirect(request.referrer or url_for('recruiter_applications'))

@app.route('/assessments/<int:app_id>/<stage>',methods=['GET','POST'])
@login_required('candidate')
def assessment(app_id,stage):
    if stage not in ('aptitude','technical'): abort(404)
    a=get_app(app_id)
    if not a or a['candidate_id']!=session['user_id']: abort(404)
    existing=db_exec("SELECT id FROM assessments WHERE application_id=%s AND stage=%s",(app_id,stage),one=True)
    if existing: flash('This assessment has already been submitted.','warning'); return redirect(url_for('application_detail',app_id=app_id))
    if stage=='technical':
        aptitude_done=db_exec("SELECT id FROM assessments WHERE application_id=%s AND stage='aptitude'",(app_id,),one=True)
        if not aptitude_done:
            flash('Complete the aptitude assessment before starting the technical assessment.','warning')
            return redirect(url_for('application_detail',app_id=app_id))
    count = 20 if stage=='aptitude' else 10
    qkey = f"assessment_questions_{app_id}_{stage}"
    question_ids = session.get(qkey)
    questions = []
    if question_ids:
        placeholders = ','.join(['%s'] * len(question_ids))
        questions = db_exec(f"SELECT * FROM questions WHERE id IN ({placeholders})", tuple(question_ids), all_rows=True)
        questions.sort(key=lambda q: question_ids.index(q['id']))
    if len(questions) != count:
        questions, question_source = create_question_set(stage, a, count)
        session[qkey] = [q['id'] for q in questions]
        session.modified = True
    else:
        question_source = 'saved generated set'
    if request.method=='POST':
        answers={str(q['id']):request.form.get(str(q['id']),'') for q in questions}; total=sum(int(q['marks']) for q in questions); earned=sum(int(q['marks']) for q in questions if answers[str(q['id'])]==q['answer_key']); score=round(earned*100/total,2) if total else 0
        violations=min(int(request.form.get('violations',0)),20)
        db_exec("INSERT INTO assessments(application_id,stage,answers_json,score,total_marks,violations) VALUES(%s,%s,%s,%s,%s,%s)",(app_id,stage,json.dumps(answers),score,total,violations),commit=True)
        col='aptitude_score' if stage=='aptitude' else 'technical_score'; db_exec(f"UPDATE applications SET {col}=%s WHERE id=%s",(score,app_id),commit=True); recalc(app_id)
        flash(f'{stage.title()} assessment submitted. Score: {score:.1f}%.','success'); return redirect(url_for('application_detail',app_id=app_id))
    for q in questions: q['options']=json.loads(q['options_json']) if isinstance(q['options_json'],str) else q['options_json']
    return render_template('assessment.html',a=a,questions=questions,stage=stage,duration=30 if stage=='aptitude' else 60,question_source=question_source)

@app.route('/resume/<int:app_id>')
@login_required('recruiter')
def download_resume(app_id):
    a=get_app(app_id)
    if not a or a['recruiter_id']!=session['user_id']: abort(404)
    return send_from_directory(app.config['UPLOAD_FOLDER'],a['resume_file'],as_attachment=True)

@app.errorhandler(413)
def too_large(e): flash('File too large. Maximum upload size is 5 MB.','danger'); return redirect(request.referrer or url_for('dashboard'))

if __name__=='__main__':
    with app.app_context():
        cur=mysql.connection.cursor()
        for statement in SCHEMA: cur.execute(statement)
        # Safe migration for databases created by an earlier project version.
        cur.execute("SHOW COLUMNS FROM applications LIKE 'resume_analysis'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE applications ADD COLUMN resume_analysis LONGTEXT NULL AFTER resume_score")
        # Add recruiter company-profile fields to existing installations.
        user_columns = {
            'company_website': 'VARCHAR(255) NULL',
            'industry': 'VARCHAR(120) NULL',
            'company_size': 'VARCHAR(40) NULL',
            'company_location': 'VARCHAR(180) NULL',
            'designation': 'VARCHAR(120) NULL',
        }
        for column, definition in user_columns.items():
            cur.execute(f"SHOW COLUMNS FROM users LIKE '{column}'")
            if not cur.fetchone():
                cur.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
        # Re-score existing applications after upgrading the matching algorithm.
        cur.execute("""SELECT a.id, a.resume_text, j.skills, j.qualification, j.experience, j.description,
                              j.resume_weight, j.aptitude_weight, j.technical_weight,
                              a.aptitude_score, a.technical_score
                       FROM applications a JOIN jobs j ON j.id=a.job_id
                       WHERE a.resume_text IS NOT NULL AND a.resume_text<>''""")
        existing_apps = cur.fetchall()
        for row in existing_apps:
            new_score, report = score_resume(row['resume_text'], row)
            final_score = (new_score * float(row['resume_weight'] or 40) / 100
                           + float(row['aptitude_score'] or 0) * float(row['aptitude_weight'] or 25) / 100
                           + float(row['technical_score'] or 0) * float(row['technical_weight'] or 35) / 100)
            cur.execute("UPDATE applications SET resume_score=%s, resume_analysis=%s, final_score=%s WHERE id=%s",
                        (new_score, json.dumps(report), round(final_score, 2), row['id']))
        mysql.connection.commit(); cur.close()
    app.run(debug=os.getenv('FLASK_DEBUG')=='1')
