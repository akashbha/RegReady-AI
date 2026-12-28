import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { ArrowRight, LockKeyhole, MailCheck, Eye, EyeOff } from "lucide-react";
import { accounts, callbackUrl, completeCallback, googleEnabled } from "@/lib/accounts";
import { useAccount } from "@/context/AccountProvider";
import { Brand } from "./LandingPage";

const titles: Record<string, string> = {
  "/login": "Welcome back",
  "/signup": "Create your account",
  "/forgot-password": "Reset your password",
  "/auth/recovery": "Choose a new password",
  "/auth/callback": "Confirm your email",
};

export function AccountPage() {
  const { pathname } = useLocation();
  return (
    <div className="rg-public rg-account">
      <header>
        <Brand />
        <Link to="/demo">Try the demo</Link>
      </header>
      <main className="rg-panel">
        <AccountForm key={pathname} path={pathname} />
      </main>
    </div>
  );
}

function AccountForm({ path }: { path: string }) {
  const session = useAccount();
  const navigate = useNavigate();
  const register = path === "/signup";
  const forgot = path === "/forgot-password";
  const reset = path === "/auth/recovery";
  const callback = reset || path === "/auth/callback";
  const [checking, setChecking] = useState(callback);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [pending, setPending] = useState(false);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (!callback) return;
    let active = true;
    void completeCallback().then((ok) => {
      if (!active) return;
      if (ok && !reset) navigate("/dashboard", { replace: true });
      else {
        setConfirmed(ok);
        if (!ok)
          setError(
            "This link is invalid or expired. Request a new email and open it in the same browser.",
          );
        setChecking(false);
      }
    });
    return () => {
      active = false;
    };
  }, [callback, reset, navigate]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!accounts || pending) return;
    const fields = new FormData(event.currentTarget);
    const email = String(fields.get("email") || "").trim();
    const password = String(fields.get("password") || "");
    setPending(true);
    setError("");
    try {
      if (reset) {
        const result = await accounts.updateUser({ password });
        if (result.error) throw result.error;
        navigate("/dashboard", { replace: true });
      } else if (forgot) {
        const result = await accounts.resetPasswordForEmail(email, { redirectTo: callbackUrl(true) });
        if (result.error) throw result.error;
        setSuccess(
          "If an account exists, open the reset email in this browser to choose a new password.",
        );
      } else {
        const result = register
          ? await accounts.signUp({ email, password, options: { emailRedirectTo: callbackUrl() } })
          : await accounts.signInWithPassword({ email, password });
        if (result.error) throw result.error;
        if (!result.data.session)
          setSuccess(
            "Check your inbox for a confirmation link. Open it in this browser, or sign in if you already have an account.",
          );
      }
    } catch {
      setError(
        register || reset
          ? "Could not save these details. Check your password and try again."
          : forgot
            ? "Could not send an email. Please try again later."
            : "Unable to sign in. Check your email, password and email confirmation.",
      );
    } finally {
      setPending(false);
    }
  };

  if (session && !callback) return <Navigate to="/dashboard" replace />;
  if (checking) return <p role="status">Checking your link…</p>;
  if (success)
    return (
      <>
        <MailCheck />
        <h1>Check your email</h1>
        <p role="status">{success}</p>
        <Link to="/login">Back to sign in</Link>
      </>
    );
  return (
    <>
      <LockKeyhole size={24} color="#08735b" />
      <h1>{titles[path]}</h1>
      {!accounts && (
        <div className="rg-info">
          Account access is off in this environment. You can still explore the example without signing
          in. <Link to="/demo">Open the demo</Link>
        </div>
      )}
      {(!callback || (reset && session && confirmed)) && (
        <form onSubmit={submit}>
          {!reset && (
            <label>
              Email address
              <input
                name="email"
                disabled={!accounts}
                type="email"
                required
                autoComplete="email"
                placeholder="you@example.com"
              />
            </label>
          )}
          {!forgot && (
            <label>
              {reset ? "New password" : "Password"}
              <span className="rg-password">
                <input
                  name="password"
                  disabled={!accounts}
                  type={visible ? "text" : "password"}
                  required
                  minLength={register || reset ? 8 : 1}
                  autoComplete={register || reset ? "new-password" : "current-password"}
                />
                <button
                  type="button"
                  aria-label={visible ? "Hide password" : "Show password"}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <EyeOff size={19} /> : <Eye size={19} />}
                </button>
              </span>
              {(register || reset) && <small>Use at least 8 characters.</small>}
            </label>
          )}
          {path === "/login" && <Link to="/forgot-password">Forgot password?</Link>}
          <button className="rg-cta" disabled={!accounts || pending}>
            {pending
              ? "Please wait…"
              : register
                ? "Create account"
                : forgot
                  ? "Email reset link"
                  : reset
                    ? "Update password"
                    : "Sign in"}
            <ArrowRight size={18} />
          </button>
          {accounts && googleEnabled && !forgot && !reset && (
            <button
              type="button"
              className="rg-cta rg-light"
              onClick={async () => {
                if (!accounts) return;
                const result = await accounts.signInWithOAuth({
                  provider: "google",
                  options: { redirectTo: callbackUrl() },
                });
                if (result.error) setError("Google sign-in is unavailable.");
              }}
            >
              Continue with Google
            </button>
          )}
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      <p>
        {path === "/login" ? (
          <>
            New here? <Link to="/signup">Create an account</Link>
          </>
        ) : (
          <Link to={reset ? "/forgot-password" : "/login"}>
            {reset ? "Request another link" : "Back to sign in"}
          </Link>
        )}
      </p>
    </>
  );
}
