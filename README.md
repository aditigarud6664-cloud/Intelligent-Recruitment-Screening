# Intelligent Resume Screening

A new Flask + MySQL recruitment platform starter, based on the supplied 10-page UI reference.

## Included features
- Recruiter and candidate registration/login with hashed passwords and role checks.
- Recruiter job creation and job listings.
- Candidate job applications with PDF resume upload (5 MB limit).
- PDF text extraction using PyMuPDF and transparent required-skill keyword matching.
- Aptitude (20 MCQs) and technical (10 MCQs) assessment flows with answer scoring.
- Requested weighted evaluation: resume 40%, aptitude 25%, technical 35%.
- Recruiter candidate ranking, resume download, and status updates.
- Browser-side camera permission, fullscreen, tab/focus, copy/paste and context-menu monitoring; three recorded violations trigger submission.

## Requirements
- Python 3.10+
- MySQL 8.0+
- Camera-enabled browser for assessments

## Windows setup
1. Install MySQL Server and create a database:

   ```sql
   CREATE DATABASE intelligent_resume_screening CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   ```

2. Open this project folder in PowerShell and create a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and enter your MySQL username/password. Set a long random `SECRET_KEY`.
4. Start the app:

   ```powershell
   python app.py
   ```

5. Open http://127.0.0.1:5000 and create a recruiter account and a candidate account.

The app creates its tables on startup. The MySQL user must have permission to create tables in the configured database.

## Assessment and proctoring limitations
- The included assessments are working multiple-choice tests. Technical questions are currently MCQs, not an executable coding IDE. A safe coding judge needs a separately isolated execution service; do not run candidate code directly inside the Flask process.
- Camera access is requested and the stream is shown during tests. Browser focus/fullscreen and certain clipboard actions are recorded. A normal website cannot reliably detect every external screen-share session or every OS-level split-screen arrangement. It also does not yet perform identity verification or robust AI face-count/gaze detection. Do not treat browser signals as definitive proof of misconduct.
- Three detected browser events trigger automatic submission. Camera disconnection is visible but does not currently auto-submit; configure this policy with your institution before production use.
- Resume matching is a baseline keyword match against the job's comma-separated required skills. It is not a semantic AI model and does not verify experience claims. Add a validated NLP model/API and human review before using it for real hiring decisions.
- The example question bank is generic. Add role-specific, reviewed questions before real assessments.

## Production hardening checklist
- Replace the development secret and disable debug mode.
- Use HTTPS, secure cookies, CSRF protection, rate limiting, email verification and password reset.
- Restrict recruiter access to their own organisation and add company verification.
- Store resumes in private object storage; scan uploads and enforce retention/deletion policies.
- Add consent, privacy notice, accessibility accommodations and an appeal path for proctoring flags.
- Add audit logs and human review; never make hiring decisions solely from automated scores.
- Add a sandboxed code-execution service for programming assessments.

## Scoring formula
`final_score = resume_score * 0.40 + aptitude_score * 0.25 + technical_score * 0.35`

Each component is a percentage from 0 to 100. The final result is therefore out of 100.


## New features: interviews, help centre and AI question generation

- Recruiters can schedule interviews after setting an application to Shortlisted, Recommended or Hired.
- Candidates can view their interview schedule and meeting/location details from My Interviews.
- Help & Support is available from the workspace navigation.
- Assessment questions are generated for each application/stage using Gemini when `GEMINI_API_KEY` is configured.
- Without a Gemini key, the app uses a randomized built-in question bank; this fallback is not AI-generated.

### Enable AI-generated assessments

Install updated dependencies:

```powershell
pip install -r requirements.txt
```

Add these values to `.env`:

```env
GEMINI_API_KEY=your_google_ai_studio_api_key
GEMINI_MODEL=gemini-2.0-flash
```

Keep the API key private. Do not commit `.env` to GitHub. Configure the same variables in Vercel Environment Variables when deploying.
