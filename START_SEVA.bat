@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
set SEVA_DEV_OTP=1
set SEVA_ADMIN_EMAILS=admin@example.test
 echo LOCAL TEST ONLY. Use fictional email addresses and the terminal OTP.
 echo For admin, sign in with admin@example.test. Open http://localhost:8001/admin after login.
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8001
:failed
pause
