@echo off
cd /d "%~dp0"
if not exist .venv (py -m venv .venv)
call .venv\Scripts\activate
pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Configure your MySQL credentials in .env, then run this file again.
echo When configured, the website will start at http://127.0.0.1:5000
pause
python app.py
