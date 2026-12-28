# Local applicant preview

Use Node 22 or later. From frontend run npm ci and npm run dev. Start the existing FastAPI server on 127.0.0.1 port 8000. Use http://127.0.0.1:5173/ for the public page. The /demo route is a fictional walkthrough and uses no account or hosted case records.

## Connect the existing Supabase project

Only when ready for hosted authentication, use these frontend process variables or a private frontend/.env.local file. Use the same project that FastAPI verifies.

- VITE_SUPABASE_URL is the HTTPS project URL ending in .supabase.co.
- VITE_SUPABASE_PUBLISHABLE_KEY must be a browser-safe sb_publishable_ key. Never supply a secret, service role key, JWT signing secret, database connection, or a backend .env file to Vite.
- VITE_ENABLE_GOOGLE_AUTH is optional. Set to true only after enabling Google in Supabase.
- Keep VITE_ENABLE_TEST_ACCESS unset. It only enables the development token form on an unconfigured Vite dev server. Playwright uses this separate mode for synthetic integration checks.

In Authentication settings, enable email/password and allow these exact local redirect URLs for the browser origin you use.

- http://127.0.0.1:5173/auth/callback
- http://127.0.0.1:5173/auth/recovery

Restart Vite. Use one browser and the same origin for the email link and the original request. Auth uses PKCE. The Supabase SDK manages session storage and refresh. The application passes the access token to existing protected FastAPI routes. Hosted authentication and durable assessment storage are separate. Verify FastAPI is using the intended persistent database and JWT issuer before relying on saved assessments. Do not use a real business or personal document for testing.

## Manual check

1. With configuration disabled, check the public homepage, language sample, demo and disabled account forms.
2. With an approved development project, register a test account and confirm the email. Create a fictional assessment. Reopen it from My assessments after refresh.
3. Sign out, check /dashboard redirects to sign-in, then test password recovery and sign-in again. Confirm a separate test account cannot view the first account's assessments.
4. Check the selected assessment after restarting the backend. The in-memory test backend cannot prove persistence.

Use only a private local environment. No public deployment or schema change is required for the demo. The voice research portal has its own invitation and storage workflow.
