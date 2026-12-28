import { createClient } from "@supabase/supabase-js";

// Only browser-safe Supabase configuration belongs in this bundle.
const url = import.meta.env.VITE_SUPABASE_URL?.trim().replace(/\/$/, "");
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY?.trim();
export const accounts =
  /^https:\/\/[a-z0-9-]+\.supabase\.co$/.test(url) && key?.startsWith("sb_publishable_")
    ? createClient(url, key, {
        auth: {
          flowType: "pkce",
          detectSessionInUrl: false,
          persistSession: true,
          autoRefreshToken: true,
        },
      }).auth
    : null;
export const googleEnabled = import.meta.env.VITE_ENABLE_GOOGLE_AUTH === "true";
export const testerMode =
  import.meta.env.DEV && import.meta.env.VITE_ENABLE_TEST_ACCESS === "true" && !accounts;

export const callbackUrl = (reset = false) =>
  window.location.origin + (reset ? "/auth/recovery" : "/auth/callback");

// Exchange only once, including in React StrictMode. Never forward callback parameters.
let exchange: Promise<boolean> | undefined;
export function completeCallback() {
  if (!exchange) {
    const code = new URLSearchParams(location.search).get("code");
    history.replaceState(history.state, "", location.pathname);
    exchange =
      accounts && code
        ? accounts
            .exchangeCodeForSession(code)
            .then(({ data, error }) => !error && !!data.session)
            .catch(() => false)
        : Promise.resolve(false);
  }
  return exchange;
}
