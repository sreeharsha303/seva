# SEVA — secure cloud-ready prototype

An upgraded version of the original Seva citizen dashboard and admin console. This is an educational workflow prototype: it is **not connected to emergency responders**, does not dispatch help, and should never be used instead of calling official emergency services. Use fictional reports for testing; avoid collecting real emergency or health details until privacy, operational and security review is complete.

## Windows local test

1. Extract the ZIP to a **new** directory. Do not overwrite your earlier working project.
2. Stop any old Seva server using Ctrl+C, because both use port 8001.
3. Open the inner `seva` directory and double-click `START_SEVA.bat`. It installs requirements and runs the FastAPI server. Leave the window open.
4. Visit http://localhost:8001. Sign in with a fictional email, e.g. citizen@example.test, and copy the OTP from the terminal. Local test mode only; it does not verify actual email ownership. Enter a fictional phone and report.
5. For admin testing, use a separate browser or incognito session and sign in with `admin@example.test`, using its own terminal OTP. Visit http://localhost:8001/admin. Assign, then Resolve. The citizen's report will update on refresh or within about 15 seconds while the tab is active.
6. Log out. A normal citizen cannot view the admin dashboard or other citizens' reports. The contact phone is not SMS verified.

The local database is `database/secure.sqlite3`. It is new and deliberately does not import old records. The local mode generates an ephemeral secret unless `SEVA_SECRET` is configured, so old local login sessions will expire when the server restarts; reports remain. Never use the local development OTP mode on the public internet.

## Cloud deployment (Vercel + PostgreSQL + email provider)

The new root `app.py` exports a FastAPI application, compatible with Vercel's FastAPI preset. No laptop or permanent Python terminal is needed once deployed. The browser uses same-origin HTTPS requests; status updates poll every 15 seconds when the page is visible, replacing the old process-local WebSocket implementation. Production requires the following configuration; there is no public terminal-OTP fallback.

1. Create a new GitHub repository named `seva-emergency-assistance` (private initially). Push the **contents of this inner seva directory**, not the ZIP. Keep `.gitignore` and do not commit secrets or database files.
2. Create a PostgreSQL database (e.g. Neon) under your own account and select a suitable region/plan. Obtain the TLS-enabled pooled connection string from the provider dashboard. Use a database role restricted to this application. Tables are created on initial app startup. Check service terms and any costs.
3. Configure a Resend account, verify your own sending domain using its DNS instructions, and create an email-sending API key. The test sender does not deliver to arbitrary recipients. Do not paste API keys in chat.
4. Open https://vercel.com/new and import the GitHub repository. Select FastAPI (or detected FastAPI preset); root directory is the folder containing `app.py`. Do not select the old `public` demo. Before deploying add the following production environment variables (see `.env.example`):
   - `DATABASE_URL`: PostgreSQL connection string with SSL.
   - `SEVA_SECRET`: random secret, at least 32 characters (generate on your machine: `python -c "import secrets; print(secrets.token_hex(32))"`).
   - `SEVA_ORIGIN`: exact canonical HTTPS site origin, with no path (e.g. `https://your-project.vercel.app`). Requests from other hosts, preview aliases or domains are intentionally rejected for writes; configure the actual final domain before testing.
   - `SEVA_ADMIN_EMAILS`: comma-separated email addresses of designated administrators. Only holders of verified email accounts in this allowlist can obtain admin privileges.
   - `RESEND_API_KEY`: email-sending API key.
   - `SEVA_EMAIL_FROM`: sender under the verified domain, e.g. `Seva <verify@your-domain.example>`.
   - `SEVA_PRODUCTION=1`. Never configure `SEVA_DEV_OTP=1` for deployment.
5. Deploy. Check `/api/health` on the canonical HTTPS URL; it must return `status: ok` and `mode: email-verification`. Test real OTP receipt using your own mailbox, logged-out access, two different citizen accounts, admin, browser refresh, phone and laptop, GPS permission, map outage and persistence across redeployments. If the domain differs from `SEVA_ORIGIN`, update the variable and redeploy.
6. Before sharing publicly, do a security review, test database recovery/backup, privacy notice, data deletion and retention process, abuse prevention, monitoring, accessible UI, provider costs and quotas. Do not imply that government authorities receive reports.

### Manual Git commands (after creating the empty repository)

```
git init
git add .
git commit -m "Upgrade Seva authentication and cloud backend"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/seva-emergency-assistance.git
git push -u origin main
```

## Architecture

HTML/CSS/JS (existing responsive layouts) → FastAPI → SQLite (local test) or PostgreSQL (cloud). Email OTPs are generated by the server, stored as keyed digests with a 5-minute expiry, and consumed atomically. Database-backed sessions use opaque hashed tokens, HTTP-only cookies, SameSite Strict, a 12-hour expiry and Secure cookies in cloud mode. Same-origin JSON mutation checks, rate limiting, server-assigned identities, server-side admin checks, report ownership, restricted status transitions and audit logs are implemented. Rate limits are fixed-window rather than a full bot-protection system. Email possession is verified only after real provider setup; phone ownership and identity documents are not verified. GPS data is sent to the selected map providers when requested; OpenStreetMap data can be incomplete. No location activity tracking is collected. Reports are not dispatched.

## Tests

Install `httpx` for local tests: `python -m pip install httpx` then `python -m unittest discover -s tests -v`. Tests use a temporary SQLite database and mocked email delivery. Use an isolated test process, without production environment variables. See TEST_RESULTS.md for current test status.

Deployment, actual PostgreSQL behavior, real email delivery, external map lookup, mobile/desktop browser rendering, and independent security review require further verification. This is not a certified production emergency system.
