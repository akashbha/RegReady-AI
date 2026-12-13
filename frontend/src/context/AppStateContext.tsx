import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import {
  ApiRequestError,
  type BusinessCaseAggregate,
  type CaseSummaryResponse,
  type EvaluationDashboardResponse,
  type LanguageOption,
  type ServicesHealthSummary,
  type SyntheticRulesetSummary,
  type SyntheticScenarioBrief,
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

  // Auth & Phase 2 Case State
  authToken: string;
  setAuthToken: (token: string) => void;
  activeCase: BusinessCaseAggregate | null;
  cases: CaseSummaryResponse[];
  scenarios: SyntheticScenarioBrief[];
  rulesetSummary: SyntheticRulesetSummary | null;
  caseLoading: boolean;
  caseError: { status: number; code: string; message: string } | null;
  clearCaseError: () => void;
  refreshCaseWorkspace: () => Promise<void>;
  createCase: (businessName: string) => Promise<void>;
  instantiateScenario: (scenarioId: string, applyFollowUp?: boolean) => Promise<void>;
  selectCase: (caseId: string) => Promise<void>;
  submitFactUpdate: (payload: {
    fact_key: string;
    value: unknown;
    is_explicit_null?: boolean;
    source_evidence_ref?: string;
    source_type?: string;
    confirmation_status?: string;
    verification_status?: string;
    correction_reason?: string | null;
    record_as_conflict_if_different?: boolean;
  }) => Promise<boolean>;
  registerEvidence: (payload: {
    evidence_type: string;
    title: string;
    status: "verified" | "conflicting" | "rejected";
  }) => Promise<boolean>;
  evaluateActiveCase: () => Promise<void>;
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
  const [authToken, setAuthTokenState] = useState<string>(() => {
    try {
      return window.sessionStorage.getItem("regready.bearer_token") || "";
    } catch {
      return "";
    }
  });

  const [languages, setLanguages] = useState<LanguageOption[]>(FALLBACK_LANGUAGES);
  const [servicesHealth, setServicesHealth] = useState<ServicesHealthSummary | null>(null);
  const [manifest, setManifest] = useState<SystemManifestResponse | null>(null);
  const [evaluationDashboard, setEvaluationDashboard] =
    useState<EvaluationDashboardResponse | null>(null);
  const [backendReachable, setBackendReachable] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const [activeCase, setActiveCaseState] = useState<BusinessCaseAggregate | null>(null);
  const activeCaseIdRef = useRef<string | null>(null);
  const setActiveCase = useCallback((nextCase: BusinessCaseAggregate | null) => {
    setActiveCaseState(nextCase);
    activeCaseIdRef.current = nextCase?.case_id || null;
    try {
      if (nextCase) {
        window.sessionStorage.setItem("regready.active_case_id", nextCase.case_id);
      } else {
        window.sessionStorage.removeItem("regready.active_case_id");
      }
    } catch {
      // Ignore storage restriction
    }
  }, []);
  if (!activeCaseIdRef.current) {
    try {
      activeCaseIdRef.current = window.sessionStorage.getItem("regready.active_case_id");
    } catch {
      activeCaseIdRef.current = null;
    }
  }
  const [cases, setCases] = useState<CaseSummaryResponse[]>([]);
  const [scenarios, setScenarios] = useState<SyntheticScenarioBrief[]>([]);
  const [rulesetSummary, setRulesetSummary] = useState<SyntheticRulesetSummary | null>(null);
  const [caseLoading, setCaseLoading] = useState(false);
  const [caseError, setCaseError] = useState<{
    status: number;
    code: string;
    message: string;
  } | null>(null);

  const setSelectedLanguage = (code: string) => {
    setSelectedLanguageState(code);
    try {
      window.localStorage.setItem("regready.language", code);
    } catch {
      // Ignore storage restriction
    }
  };

  const setAuthToken = (token: string) => {
    const trimmed = token.trim();
    setAuthTokenState(trimmed);
    setCaseError(null);
    try {
      if (trimmed) {
        window.sessionStorage.setItem("regready.bearer_token", trimmed);
      } else {
        window.sessionStorage.removeItem("regready.bearer_token");
      }
    } catch {
      // Ignore storage restriction
    }
    if (!trimmed) {
      setActiveCase(null);
      setCases([]);
      setScenarios([]);
      setRulesetSummary(null);
    }
  };

  const handleApiFailure = (err: unknown) => {
    if (err instanceof ApiRequestError) {
      setCaseError({ status: err.status, code: err.code, message: err.message });
    } else {
      setCaseError({
        status: 0,
        code: "network_error",
        message: err instanceof Error ? err.message : "Request failed",
      });
    }
  };

  const refreshBackendState = useCallback(async () => {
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
  }, []);

  const refreshCaseWorkspace = useCallback(async () => {
    if (!authToken) {
      return;
    }
    setCaseLoading(true);
    setCaseError(null);
    try {
      const [caseList, scenarioList, ruleset] = await Promise.all([
        regreadyApi.listCases(authToken),
        regreadyApi.listSyntheticScenarios(authToken).catch(() => []),
        regreadyApi.getSyntheticRuleset(authToken).catch(() => null),
      ]);
      setCases(caseList);
      setScenarios(scenarioList);
      setRulesetSummary(ruleset);
      if (activeCaseIdRef.current) {
        const refreshed = await regreadyApi.getCase(authToken, activeCaseIdRef.current);
        setActiveCase(refreshed);
      }
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  }, [authToken]);

  useEffect(() => {
    void refreshBackendState();
  }, [refreshBackendState]);

  useEffect(() => {
    if (authToken) {
      void refreshCaseWorkspace();
    }
  }, [authToken, refreshCaseWorkspace]);

  const createCase = async (businessName: string) => {
    if (!authToken) return;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const created = await regreadyApi.createCase(authToken, businessName, selectedLanguage);
      setActiveCase(created);
      const caseList = await regreadyApi.listCases(authToken);
      setCases(caseList);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  };

  const instantiateScenario = async (scenarioId: string, applyFollowUp = true) => {
    if (!authToken) return;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const created = await regreadyApi.instantiateScenario(authToken, scenarioId, applyFollowUp);
      setActiveCase(created);
      const caseList = await regreadyApi.listCases(authToken);
      setCases(caseList);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  };

  const selectCase = async (caseId: string) => {
    if (!authToken) return;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const loaded = await regreadyApi.getCase(authToken, caseId);
      setActiveCase(loaded);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  };

  const submitFactUpdate = async (payload: {
    fact_key: string;
    value: unknown;
    is_explicit_null?: boolean;
    source_evidence_ref?: string;
    source_type?: string;
    confirmation_status?: string;
    verification_status?: string;
    correction_reason?: string | null;
    record_as_conflict_if_different?: boolean;
  }): Promise<boolean> => {
    if (!authToken || !activeCase) return false;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const updated = await regreadyApi.updateFact(authToken, activeCase.case_id, {
        expected_revision: activeCase.case_revision,
        ...payload,
      });
      setActiveCase(updated);
      const caseList = await regreadyApi.listCases(authToken);
      setCases(caseList);
      return true;
    } catch (err) {
      handleApiFailure(err);
      return false;
    } finally {
      setCaseLoading(false);
    }
  };

  const registerEvidence = async (payload: {
    evidence_type: string;
    title: string;
    status: "verified" | "conflicting" | "rejected";
  }): Promise<boolean> => {
    if (!authToken || !activeCase) return false;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const updated = await regreadyApi.registerEvidence(authToken, activeCase.case_id, {
        expected_revision: activeCase.case_revision,
        ...payload,
      });
      setActiveCase(updated);
      const caseList = await regreadyApi.listCases(authToken);
      setCases(caseList);
      return true;
    } catch (err) {
      handleApiFailure(err);
      return false;
    } finally {
      setCaseLoading(false);
    }
  };

  const evaluateActiveCase = async () => {
    if (!authToken || !activeCase) return;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const updated = await regreadyApi.evaluateCase(
        authToken,
        activeCase.case_id,
        activeCase.case_revision,
      );
      setActiveCase(updated);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  };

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
        authToken,
        setAuthToken,
        activeCase,
        cases,
        scenarios,
        rulesetSummary,
        caseLoading,
        caseError,
        clearCaseError: () => setCaseError(null),
        refreshCaseWorkspace,
        createCase,
        instantiateScenario,
        selectCase,
        submitFactUpdate,
        registerEvidence,
        evaluateActiveCase,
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
