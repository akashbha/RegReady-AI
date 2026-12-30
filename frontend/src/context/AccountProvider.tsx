import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { Session } from "@supabase/supabase-js";
import { accounts } from "@/lib/accounts";
import { AppStateProvider } from "./AppStateContext";

const Account = createContext<Session | null>(null);
export const useAccount = () => useContext(Account);

export function AccountProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null | undefined>(accounts ? undefined : null);
  useEffect(() => {
    if (!accounts) return;
    const { data } = accounts.onAuthStateChange((_event, next) => setSession(next));
    return () => data.subscription.unsubscribe();
  }, []);
  if (session === undefined)
    return (
      <p role="status" className="p-8">
        Checking your session…
      </p>
    );
  return (
    <Account.Provider value={session}>
      <AppStateProvider
        key={session?.user.id ?? "visitor"}
        accountToken={session?.access_token}
        caseKey={session ? "regready.active_case_id." + session.user.id : "regready.active_case_id"}
      >
        {children}
      </AppStateProvider>
    </Account.Provider>
  );
}
