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

## Cloud deployment (Vercel + PostgreSQL + Firebase)

The live demo is https://seva-emergency-assistance.vercel.app. This package contains source from deployed commit `c94c7f10a7158e34e684257091e93981cd6fe744`, with documentation refreshed for sharing. It excludes production credentials and database records.

1. Create your own GitHub repository and push the contents of this folder.
2. Create your own Neon PostgreSQL database and obtain a TLS-enabled connection string.
3. Create your own Firebase project, register a web app, enable Google and Email/Password authentication, and add your deployment domain to Authorized domains. Copy the public web SDK configuration. Resend is not required.
4. Import your GitHub repository into Vercel using the FastAPI preset. Configure the production environment variables from `.env.example` in the Vercel dashboard:
   - `DATABASE_URL`: your PostgreSQL connection string.
   - `SEVA_SECRET`: a unique random secret of at least 32 characters.
   - `SEVA_ORIGIN`: your exact canonical HTTPS website origin.
   - `SEVA_ADMIN_EMAILS`: your designated verified admin email addresses.
   - `FIREBASE_PROJECT_ID`: your Firebase project ID.
   - `FIREBASE_WEB_CONFIG`: your Firebase web SDK configuration as a JSON object.
   - `SEVA_PRODUCTION=1`. Never enable `SEVA_DEV_OTP` on a public server.
5. Deploy and check `/api/health` for status `ok`, mode `firebase`. Test sign-in, user isolation, admin permissions, reports, map failures and mobile installation using fictional information. Keep preview deployments protected. Use your own credentials and cloud resources, not those of the original demo.
6. Before any public use, perform independent security and privacy review, implement appropriate data retention/deletion, and check provider quotas and costs. This is not an actual emergency dispatch service.

## Mobile installation

Open the live demo in Chrome on Android or Safari on iOS and choose Install app or Add to Home Screen if available. This is an online-only web app with a manifest, not an APK. Installation support depends on the browser; actual mobile installation and the improved map provider still require live verification.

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

HTML/CSS/JavaScript → FastAPI → SQLite (local test) or Neon PostgreSQL (cloud). Cloud sign-in uses Firebase verified identities; the backend validates signed tokens and issues opaque database-backed sessions using HTTP-only, SameSite Lax cookies (Secure on cloud). Local development uses terminal OTPs and fictional emails only. The backend implements role checks, ownership checks, fixed-window rate limiting, same-origin JSON mutation checks, restricted report status transitions and audit logs. Report status refreshes approximately every 15 seconds while the page is visible. The nearby directory uses external OpenStreetMap providers and may be unavailable; a manual map search fallback is available. Report data is not stored in an offline cache.

## Tests

Install dependencies with `python -m pip install -r requirements.txt httpx`, then run `python -m unittest discover -s tests -v`. Tests use temporary SQLite data and mocked provider responses or test signing keys. Run without production environment variables. See TEST_RESULTS.md for details.
