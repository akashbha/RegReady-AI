import React, { createContext, useContext, useEffect, useState } from "react";
import {
  type EvaluationDashboardResponse,
  type LanguageOption,
  type ServicesHealthSummary,
  type SystemManifestResponse,
  regreadyApi,
} from "@/lib/api";

const FALLBACK_LANGUAGES: LanguageOption[] = [
  { code: "en-IN", display_name: "English (India)", native_name: "English", sarvam_supported: true },
  { code: "hi-IN", display_name: "Hindi", native_name: "हिन्दी", sarvam_supported: true },
  { code: "ta-IN", display_name: "Tamil", native_name: "தமிழ்", sarvam_supported: true },
  { code: "te-IN", display_name: "Telugu", native_name: "తెలుగు", sarvam_supported: true },
  { code: "bn-IN", display_name: "Bengali", native_name: "বাংলা", sarvam_supported: true },
  { code: "mr-IN", display_name: "Marathi", native_name: "मराठी", sarvam_supported: true },
  { code: "kn-IN", display_name: "Kannada", native_name: "ಕನ್ನಡ", sarvam_supported: true },
  { code: "gu-IN", display_name: "Gujarati", native_name: "ગુજરાતી", sarvam_supported: true },
];

interface AppStateContextValue {
  selectedLanguage: string;
  setSelectedLanguage: (code: string) => void;
  languages: LanguageOption[];
  servicesHealth: ServicesHealthSummary | null;
  manifest: SystemManifestResponse | null;
  evaluationDashboard: EvaluationDashboardResponse | null;
  backendReachable: boolean;
  backendError: string | null;
  refreshBackendState: () => Promise<void>;
}

const AppStateContext = createContext<AppStateContextValue | undefined>(undefined);

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [selectedLanguage, setSelectedLanguageState] = useState<string>(() => {
    try {
      return window.localStorage.getItem("regready.language") || "en-IN";
    } catch {
      return "en-IN";
    }
  });
  const [languages, setLanguages] = useState<LanguageOption[]>(FALLBACK_LANGUAGES);
  const [servicesHealth, setServicesHealth] = useState<ServicesHealthSummary | null>(null);
  const [manifest, setManifest] = useState<SystemManifestResponse | null>(null);
  const [evaluationDashboard, setEvaluationDashboard] =
    useState<EvaluationDashboardResponse | null>(null);
  const [backendReachable, setBackendReachable] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const setSelectedLanguage = (code: string) => {
    setSelectedLanguageState(code);
    try {
      window.localStorage.setItem("regready.language", code);
    } catch {
      // Ignore storage restriction in restricted browser contexts
    }
  };

  const refreshBackendState = async () => {
    try {
      const [healthRes, langsRes, manifestRes, evalRes] = await Promise.all([
        regreadyApi.getServicesHealth(),
        regreadyApi.getLanguages(),
        regreadyApi.getSystemManifest(),
        regreadyApi.getEvaluationRuns(),
      ]);
      setServicesHealth(healthRes);
      setLanguages(langsRes);
      setManifest(manifestRes);
      setEvaluationDashboard(evalRes);
      setBackendReachable(true);
      setBackendError(null);
    } catch (err) {
      setBackendReachable(false);
      setBackendError(err instanceof Error ? err.message : "Backend API unavailable");
    }
  };

  useEffect(() => {
    void refreshBackendState();
  }, []);

  return (
    <AppStateContext.Provider
      value={{
        selectedLanguage,
        setSelectedLanguage,
        languages,
        servicesHealth,
        manifest,
        evaluationDashboard,
        backendReachable,
        backendError,
        refreshBackendState,
      }}
    >
      {children}
    </AppStateContext.Provider>
  );
}

export function useAppState() {
  const ctx = useContext(AppStateContext);
  if (!ctx) {
    throw new Error("useAppState must be used inside AppStateProvider");
  }
  return ctx;
}
