import { accounts, testerMode } from "@/lib/accounts";
import { useLocation } from "react-router-dom";
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import {
  ApiRequestError,
  type BusinessCaseAggregate,
  type CaseSummaryResponse,
  type ConfirmationTurnResponse,
  type DocumentExtractionActionResponse,
  type EvaluationDashboardResponse,
  type EvaluationRunRecord,
  type GenerateReadinessPdfResponse,
  type KnowledgeBenchmarksResponse,
  type KnowledgeQueryResponse,
  type LanguageOption,
  type OCRCapabilityReport,
  type ProviderStatusReport,
  type RegulatorySourceRecord,
  type ServicesHealthSummary,
  type SyntheticRulesetSummary,
  type SyntheticScenarioBrief,
  type SystemManifestResponse,
  type VoiceTurnResponse,
  type WorkflowStateResponse,
  type WorkflowStepResult,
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
  providerStatus: ProviderStatusReport | null;
  manifest: SystemManifestResponse | null;
  evaluationDashboard: EvaluationDashboardResponse | null;
  evaluationForbidden: boolean;
  canExecuteEvaluation: boolean;
  executeEvaluationRun: (payload?: { run_label?: string; suites?: string[] }) => Promise<EvaluationRunRecord | null>;
  downloadEvaluationReport: (runId: string, format: "json" | "csv") => Promise<void>;
  backendReachable: boolean;
  backendError: string | null;
  refreshBackendState: () => Promise<void>;
  probeLiveProviders: () => Promise<void>;

  // Auth & Phase 2 Case State
  authToken: string;
  staffRole: "admin" | "reviewer" | null;
  setAuthToken: (token: string) => void;
  activeCase: BusinessCaseAggregate | null;
  cases: CaseSummaryResponse[];
  scenarios: SyntheticScenarioBrief[];
  rulesetSummary: SyntheticRulesetSummary | null;
  caseLoading: boolean;
  caseError: { status: number; code: string; message: string } | null;
  clearCaseError: () => void;
  refreshCaseWorkspace: () => Promise<void>;
  createCase: (businessName: string) => Promise<boolean>;
  instantiateScenario: (scenarioId: string, applyFollowUp?: boolean) => Promise<boolean>;
  selectCase: (caseId: string) => Promise<boolean>;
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
  evaluateActiveCase: () => Promise<void>;
  switchLanguage: (code: string) => Promise<void>;
  submitVoiceTurn: (payload: {
    audioBlob: Blob;
    filename: string;
    languageCode: string;
    durationSeconds: number;
    synthesizeReply: boolean;
    signal?: AbortSignal;
  }) => Promise<VoiceTurnResponse | null>;
  submitTextTurn: (payload: {
    text: string;
    languageCode: string;
    synthesizeReply: boolean;
  }) => Promise<VoiceTurnResponse | null>;
  confirmCandidates: (payload: {
    items: Array<{
      candidate_id: string;
      action: "confirm" | "correct" | "reject";
      corrected_value?: unknown;
      correction_reason?: string | null;
    }>;
    presentedCandidateIds?: string[];
    synthesizeReply: boolean;
  }) => Promise<ConfirmationTurnResponse | null>;
  speakText: (text: string, languageCode: string) => Promise<string | null>;
  lastVoiceTurn: VoiceTurnResponse | null;
  lastConfirmationTurn: ConfirmationTurnResponse | null;
  lastSpokenAudioUrl: string | null;
  lastSpokenText: string | null;
  sources: RegulatorySourceRecord[];
  ocrCapabilities: OCRCapabilityReport | null;
  knowledgeBenchmarks: KnowledgeBenchmarksResponse | null;
  refreshSources: () => Promise<void>;
  uploadAndExtractDocument: (payload: {
    file: File;
    documentType: string;
  }) => Promise<DocumentExtractionActionResponse | null>;
  resolveDocumentExtraction: (payload: {
    extractionId: string;
    action: "accept_document_facts" | "flag_conflict" | "reject_extraction";
    acceptedFieldKeys?: string[];
    overrideConflictingFields?: boolean;
    resolutionNotes?: string;
    synthesizeReply?: boolean;
  }) => Promise<DocumentExtractionActionResponse | null>;
  queryKnowledge: (payload: {
    query: string;
    mode?: "keyword_only" | "vector_only" | "hybrid";
    speakExplanation?: boolean;
  }) => Promise<KnowledgeQueryResponse | null>;
  workflowState: WorkflowStateResponse | null;
  lastWorkflowStep: WorkflowStepResult | null;
  refreshWorkflowState: (caseId?: string) => Promise<void>;
  runWorkflowTextTurn: (payload: {
    text: string;
    languageCode: string;
    synthesizeReply: boolean;
    verbalizeWithLlm?: boolean;
  }) => Promise<WorkflowStepResult | null>;
  runWorkflowVoiceTurn: (payload: {
    audioBlob: Blob;
    filename: string;
    languageCode: string;
    durationSeconds: number;
    synthesizeReply: boolean;
    verbalizeWithLlm?: boolean;
    signal?: AbortSignal;
  }) => Promise<WorkflowStepResult | null>;
  resumeWorkflow: (payload: {
    items?: Array<{
      candidate_id: string;
      action: "confirm" | "correct" | "reject";
      corrected_value?: unknown;
      correction_reason?: string | null;
    }>;
    presentedCandidateIds?: string[];
    factKey?: string | null;
    value?: unknown;
    synthesizeReply: boolean;
    verbalizeWithLlm?: boolean;
  }) => Promise<WorkflowStepResult | null>;
  generateReadinessPdf: (
    packId: string,
    languageCode?: string,
  ) => Promise<GenerateReadinessPdfResponse | null>;
  downloadReadinessPdf: (packId: string, historical?: boolean) => Promise<boolean>;
  requestEscalation: (payload: {
    trigger_reason?: string;
    summary: string;
    unresolved_items?: string[];
  }) => Promise<BusinessCaseAggregate | null>;
  respondToEscalation: (payload: {
    escalationId: string;
    clarificationResponse: string;
  }) => Promise<BusinessCaseAggregate | null>;
}

const AppStateContext = createContext<AppStateContextValue | undefined>(undefined);

// Display and request hint only. FastAPI verifies every privileged request.
function getStaffRole(token: string): "admin" | "reviewer" | null {
  if (!token) return null;
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const claims = JSON.parse(atob(payload));
    const role = claims.app_metadata?.role || claims.role;
    return role === "admin" || role === "reviewer" ? role : null;
  } catch {
    return null;
  }
}

export function AppStateProvider({ children, accountToken, caseKey }: { children: React.ReactNode; accountToken?: string; caseKey: string }) {
  const [selectedLanguage, setSelectedLanguageState] = useState<string>(() => {
    try {
      return window.localStorage.getItem("regready.language") || "en-IN";
    } catch {
      return "en-IN";
    }
  });
  const [testToken, setAuthTokenState] = useState<string>(() => {
    if (!testerMode) return "";
    try {
      return window.sessionStorage.getItem("regready.bearer_token") || "";
    } catch {
      return "";
    }
  });

  const authToken = accountToken || testToken;
  const [languages, setLanguages] = useState<LanguageOption[]>(FALLBACK_LANGUAGES);
  const [servicesHealth, setServicesHealth] = useState<ServicesHealthSummary | null>(null);
  const [providerStatus, setProviderStatus] = useState<ProviderStatusReport | null>(null);
  const [manifest, setManifest] = useState<SystemManifestResponse | null>(null);
  const [lastVoiceTurn, setLastVoiceTurn] = useState<VoiceTurnResponse | null>(null);
  const [lastConfirmationTurn, setLastConfirmationTurn] =
    useState<ConfirmationTurnResponse | null>(null);
  const [lastSpokenAudioUrl, setLastSpokenAudioUrl] = useState<string | null>(null);
  const [lastSpokenText, setLastSpokenText] = useState<string | null>(null);
  const [workflowState, setWorkflowState] = useState<WorkflowStateResponse | null>(null);
  const [lastWorkflowStep, setLastWorkflowStep] = useState<WorkflowStepResult | null>(null);
  const [evaluationDashboard, setEvaluationDashboard] =
    useState<EvaluationDashboardResponse | null>(null);
  const staffRole = getStaffRole(authToken);
  const { pathname } = useLocation();
  const evaluating = pathname === "/evaluation";
  const needsStaffSources = !!staffRole && (pathname === "/reviewer" || pathname === "/sources");
  const [evaluationDenied, setEvaluationDenied] = useState(false);
  const evaluationForbidden = !!authToken && (!staffRole || evaluationDenied);
  const canExecuteEvaluation = staffRole === "admin" && !evaluationForbidden;
  const [backendReachable, setBackendReachable] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const [activeCase, setActiveCaseState] = useState<BusinessCaseAggregate | null>(null);
  const activeCaseIdRef = useRef<string | null>(null);
  const setActiveCase = useCallback((nextCase: BusinessCaseAggregate | null) => {
    setActiveCaseState(nextCase);
    activeCaseIdRef.current = nextCase?.case_id || null;
    try {
      if (nextCase) {
        window.sessionStorage.setItem(caseKey, nextCase.case_id);
      } else {
        window.sessionStorage.removeItem(caseKey);
      }
    } catch {
      // Ignore storage restriction
    }
  }, [caseKey]);
  if (!activeCaseIdRef.current) {
    try {
      activeCaseIdRef.current = window.sessionStorage.getItem(caseKey);
    } catch {
      activeCaseIdRef.current = null;
    }
  }
  const [cases, setCases] = useState<CaseSummaryResponse[]>([]);
  const [scenarios, setScenarios] = useState<SyntheticScenarioBrief[]>([]);
  const [rulesetSummary, setRulesetSummary] = useState<SyntheticRulesetSummary | null>(null);
  const [sources, setSources] = useState<RegulatorySourceRecord[]>([]);
  const [ocrCapabilities, setOcrCapabilities] = useState<OCRCapabilityReport | null>(null);
  const [knowledgeBenchmarks, setKnowledgeBenchmarks] =
    useState<KnowledgeBenchmarksResponse | null>(null);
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
    if (accounts && !token) {
      void accounts.signOut({ scope: "local" }).then(({error}) => {
        if (error) setCaseError({status: 0, code:"sign_out", message:"Sign out failed. Please retry."});
      });
      return;
    }
    if (!testerMode) return;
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
      setWorkflowState(null);
      setLastWorkflowStep(null);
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

  const healthRequest = useRef(0);
  const refreshBackendState = useCallback(async () => {
    const id = ++healthRequest.current;
    // Only the API health check controls the global connectivity warning.
    try {
      const health = await regreadyApi.getHealth();
      if (id !== healthRequest.current) return;
      if (health.status !== "ok") throw new Error("Health check failed");
      setBackendReachable(true);
      setBackendError(null);
    } catch (err) {
      if (id !== healthRequest.current) return;
      setBackendReachable(false);
      setBackendError(err instanceof Error ? err.message : "Backend API unavailable");
      return;
    }
    const [services, providers, langs, system] = await Promise.allSettled([
      regreadyApi.getServicesHealth(),
      regreadyApi.getProviderStatus(),
      regreadyApi.getLanguages(),
      regreadyApi.getSystemManifest(),
    ]);
    if (id !== healthRequest.current) return;
    if (services.status === "fulfilled") setServicesHealth(services.value);
    if (providers.status === "fulfilled") setProviderStatus(providers.value);
    if (langs.status === "fulfilled") setLanguages(langs.value);
    if (system.status === "fulfilled") setManifest(system.value);
  }, []);

  useEffect(() => {
    let active = true;
    setEvaluationDashboard(null);
    setKnowledgeBenchmarks(null);
    setEvaluationDenied(false);
    if (!evaluating || !staffRole || !backendReachable) return;
    void regreadyApi.getEvaluationRuns(authToken).then(
      (data) => { if (active) setEvaluationDashboard(data); },
      (err) => {
        if (active && err instanceof ApiRequestError && err.status === 403) {
          setEvaluationDenied(true);
        }
      },
    );
    void regreadyApi.getKnowledgeBenchmarks(authToken).then(
      (data) => { if (active) setKnowledgeBenchmarks(data); },
      () => { if (active) setKnowledgeBenchmarks(null); },
    );
    return () => { active = false; };
  }, [authToken, staffRole, backendReachable, evaluating]);

  const probeLiveProviders = async () => {
    if (!authToken) return;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const report = await regreadyApi.probeLiveProviders(authToken);
      setProviderStatus(report);
      await refreshBackendState();
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  };

  const workspaceRequest = useRef(0);
  const refreshCaseWorkspace = useCallback(async () => {
    if (!authToken || staffRole) {
      return;
    }
    const request = ++workspaceRequest.current;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const [caseList, scenarioList, ruleset, srcList, ocrRes] = await Promise.all([
        regreadyApi.listCases(authToken),
        regreadyApi.listSyntheticScenarios(authToken).catch(() => []),
        regreadyApi.getSyntheticRuleset(authToken).catch(() => null),
        regreadyApi.listSources(authToken).catch(() => []),
        regreadyApi.getOcrCapabilities(authToken).catch(() => null),
      ]);
      if (request !== workspaceRequest.current) return;
      setCases(caseList);
      setScenarios(scenarioList);
      setRulesetSummary(ruleset);
      setSources(srcList);
      setOcrCapabilities(ocrRes);
      if (activeCaseIdRef.current) {
        const refreshed = await regreadyApi.getCase(authToken, activeCaseIdRef.current);
        if (request !== workspaceRequest.current) return;
        setActiveCase(refreshed);
        const wf = await regreadyApi
          .getWorkflowState(authToken, activeCaseIdRef.current)
          .catch(() => null);
        if (request === workspaceRequest.current) setWorkflowState(wf);
      }
    } catch (err) {
      if (request === workspaceRequest.current) handleApiFailure(err);
    } finally {
      if (request === workspaceRequest.current) setCaseLoading(false);
    }
  }, [authToken, staffRole]);

  useEffect(() => {
    const refresh = () => void refreshBackendState();
    // A discarded StrictMode mount must not start a second HTTP batch.
    const start = window.setTimeout(refresh, 0);
    window.addEventListener("online", refresh);
    return () => {
      window.clearTimeout(start);
      ++healthRequest.current;
      window.removeEventListener("online", refresh);
    };
  }, [refreshBackendState]);

  useEffect(() => {
    if (!authToken || staffRole) {
      setCaseLoading(false);
      return;
    }
    const start = window.setTimeout(() => void refreshCaseWorkspace(), 0);
    return () => {
      window.clearTimeout(start);
      ++workspaceRequest.current;
    };
  }, [authToken, staffRole, refreshCaseWorkspace]);

  const createCase = async (businessName: string) => {
    if (!authToken) return false;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const created = await regreadyApi.createCase(authToken, businessName, selectedLanguage);
      setActiveCase(created);
      setWorkflowState(null);
      setLastWorkflowStep(null);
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

  const instantiateScenario = async (scenarioId: string, applyFollowUp = true) => {
    if (!authToken) return false;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const created = await regreadyApi.instantiateScenario(authToken, scenarioId, applyFollowUp);
      setActiveCase(created);
      setWorkflowState(null);
      setLastWorkflowStep(null);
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

  const selectCase = async (caseId: string) => {
    if (!authToken) return false;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const loaded = await regreadyApi.getCase(authToken, caseId);
      setActiveCase(loaded);
      const wf = await regreadyApi.getWorkflowState(authToken, caseId).catch(() => null);
      setWorkflowState(wf);
      return true;
    } catch (err) {
      handleApiFailure(err);
      return false;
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
      if (activeCaseIdRef.current) {
        const wf = await regreadyApi
          .getWorkflowState(authToken, activeCaseIdRef.current)
          .catch(() => null);
        setWorkflowState(wf);
      }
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

  const switchLanguage = async (code: string) => {
    setSelectedLanguage(code);
    if (!authToken || !activeCase) return;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const updated = await regreadyApi.switchCaseLanguage(
        authToken,
        activeCase.case_id,
        activeCase.case_revision,
        code,
      );
      setActiveCase(updated);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setCaseLoading(false);
    }
  };

  const submitVoiceTurn = async (payload: {
    audioBlob: Blob;
    filename: string;
    languageCode: string;
    durationSeconds: number;
    synthesizeReply: boolean;
    signal?: AbortSignal;
  }): Promise<VoiceTurnResponse | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const form = new FormData();
      form.append("audio", payload.audioBlob, payload.filename);
      form.append("expected_revision", String(activeCase.case_revision));
      form.append("language_code", payload.languageCode);
      form.append("declared_duration_seconds", payload.durationSeconds.toFixed(2));
      form.append("synthesize_reply", payload.synthesizeReply ? "true" : "false");

      const res = await regreadyApi.submitVoiceTurn(authToken, expectedCaseId, form, payload.signal);
      // Guard against stale response if user switched cases during upload
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      setLastVoiceTurn(res);
      setLastSpokenText(res.response_text);
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      return res;
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        return null;
      }
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const submitTextTurn = async (payload: {
    text: string;
    languageCode: string;
    synthesizeReply: boolean;
  }): Promise<VoiceTurnResponse | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.submitTextTurn(authToken, expectedCaseId, {
        expected_revision: activeCase.case_revision,
        text: payload.text,
        language_code: payload.languageCode,
        synthesize_reply: payload.synthesizeReply,
      });
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      setLastVoiceTurn(res);
      setLastSpokenText(res.response_text);
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const confirmCandidates = async (payload: {
    items: Array<{
      candidate_id: string;
      action: "confirm" | "correct" | "reject";
      corrected_value?: unknown;
      correction_reason?: string | null;
    }>;
    presentedCandidateIds?: string[];
    synthesizeReply: boolean;
  }): Promise<ConfirmationTurnResponse | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.confirmCandidates(authToken, expectedCaseId, {
        expected_revision: activeCase.case_revision,
        items: payload.items,
        presented_candidate_ids: payload.presentedCandidateIds,
        synthesize_reply: payload.synthesizeReply,
      });
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      setLastConfirmationTurn(res);
      setLastSpokenText(res.response_text);
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      const caseList = await regreadyApi.listCases(authToken);
      setCases(caseList);
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const speakText = async (text: string, languageCode: string): Promise<string | null> => {
    if (!authToken || !activeCase || !text.trim()) return null;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.speakText(authToken, activeCase.case_id, {
        text,
        language_code: languageCode === "unknown" ? selectedLanguage : languageCode,
      });
      const url = `data:${res.mime_type};base64,${res.audio_base64}`;
      setLastSpokenAudioUrl(url);
      setLastSpokenText(text);
      return url;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const sourceRequest = useRef(0);
  const refreshSources = useCallback(async () => {
    if (!authToken) return;
    const request = ++sourceRequest.current;
    try {
      const list = await regreadyApi.listSources(authToken);
      if (request === sourceRequest.current) setSources(list);
    } catch (err) {
      if (request === sourceRequest.current) handleApiFailure(err);
    }
  }, [authToken]);

  useEffect(() => {
    if (!needsStaffSources) return;
    const start = window.setTimeout(() => void refreshSources(), 0);
    return () => {
      window.clearTimeout(start);
      ++sourceRequest.current;
    };
  }, [needsStaffSources, refreshSources]);

  const uploadAndExtractDocument = async (payload: {
    file: File;
    documentType: string;
  }): Promise<DocumentExtractionActionResponse | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const form = new FormData();
      form.append("document_type", payload.documentType);
      form.append("expected_revision", String(activeCase.case_revision));
      form.append("file", payload.file, payload.file.name);
      const uploaded = await regreadyApi.uploadCaseFile(authToken, expectedCaseId, form);
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(uploaded.case);

      const extRes = await regreadyApi.extractCaseDocument(
        authToken,
        expectedCaseId,
        uploaded.document.document_id,
      );
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(extRes.case);
      if (extRes.voice_summary_text) {
        setLastSpokenText(extRes.voice_summary_text);
      }
      return extRes;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const resolveDocumentExtraction = async (payload: {
    extractionId: string;
    action: "accept_document_facts" | "flag_conflict" | "reject_extraction";
    acceptedFieldKeys?: string[];
    overrideConflictingFields?: boolean;
    resolutionNotes?: string;
    synthesizeReply?: boolean;
  }): Promise<DocumentExtractionActionResponse | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.resolveDocumentExtraction(
        authToken,
        expectedCaseId,
        payload.extractionId,
        {
          expected_revision: activeCase.case_revision,
          action: payload.action,
          accepted_field_keys: payload.acceptedFieldKeys,
          override_conflicting_fields: payload.overrideConflictingFields,
          resolution_notes: payload.resolutionNotes,
          language_code: selectedLanguage,
          synthesize_reply: Boolean(payload.synthesizeReply),
        },
      );
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      if (res.voice_summary_text) {
        setLastSpokenText(res.voice_summary_text);
      }
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const queryKnowledge = async (payload: {
    query: string;
    mode?: "keyword_only" | "vector_only" | "hybrid";
    speakExplanation?: boolean;
  }): Promise<KnowledgeQueryResponse | null> => {
    if (!authToken) return null;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.queryKnowledge(authToken, {
        query: payload.query,
        journey_code: activeCase?.journey_id || "SYNTHETIC-MSME-REG-2026",
        case_id: activeCase?.case_id || null,
        mode: payload.mode || "hybrid",
        language_code: selectedLanguage,
        speak_explanation: Boolean(payload.speakExplanation),
      });
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
        setLastSpokenText(res.answer_text);
      }
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const refreshWorkflowState = useCallback(
    async (explicitCaseId?: string) => {
      const targetId = explicitCaseId || activeCaseIdRef.current;
      if (!authToken || !targetId) return;
      try {
        const res = await regreadyApi.getWorkflowState(authToken, targetId);
        setWorkflowState(res);
      } catch {
        setWorkflowState(null);
      }
    },
    [authToken],
  );

  const runWorkflowTextTurn = async (payload: {
    text: string;
    languageCode: string;
    synthesizeReply: boolean;
    verbalizeWithLlm?: boolean;
  }): Promise<WorkflowStepResult | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.runWorkflowTextTurn(authToken, expectedCaseId, {
        expected_revision: activeCase.case_revision,
        text: payload.text,
        language_code: payload.languageCode,
        idempotency_key: `lg-txt-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        synthesize_reply: payload.synthesizeReply,
        verbalize_with_llm: Boolean(payload.verbalizeWithLlm),
      });
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      setLastWorkflowStep(res);
      await refreshWorkflowState(expectedCaseId);
      if (res.response_text) {
        setLastSpokenText(res.response_text);
      }
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const runWorkflowVoiceTurn = async (payload: {
    audioBlob: Blob;
    filename: string;
    languageCode: string;
    durationSeconds: number;
    synthesizeReply: boolean;
    verbalizeWithLlm?: boolean;
    signal?: AbortSignal;
  }): Promise<WorkflowStepResult | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const form = new FormData();
      form.append("audio", payload.audioBlob, payload.filename);
      form.append("expected_revision", String(activeCase.case_revision));
      form.append("language_code", payload.languageCode);
      form.append("stt_mode", "codemix");
      form.append("declared_duration_seconds", String(payload.durationSeconds));
      form.append("synthesize_reply", payload.synthesizeReply ? "true" : "false");
      form.append("verbalize_with_llm", payload.verbalizeWithLlm ? "true" : "false");
      form.append(
        "idempotency_key",
        `lg-voc-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      );
      const res = await regreadyApi.runWorkflowVoiceTurn(
        authToken,
        expectedCaseId,
        form,
        payload.signal,
      );
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      setLastWorkflowStep(res);
      await refreshWorkflowState(expectedCaseId);
      if (res.response_text) {
        setLastSpokenText(res.response_text);
      }
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const resumeWorkflow = async (payload: {
    items?: Array<{
      candidate_id: string;
      action: "confirm" | "correct" | "reject";
      corrected_value?: unknown;
      correction_reason?: string | null;
    }>;
    presentedCandidateIds?: string[];
    factKey?: string | null;
    value?: unknown;
    synthesizeReply: boolean;
    verbalizeWithLlm?: boolean;
  }): Promise<WorkflowStepResult | null> => {
    if (!authToken || !activeCase) return null;
    const expectedCaseId = activeCase.case_id;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.resumeWorkflow(authToken, expectedCaseId, {
        expected_revision: activeCase.case_revision,
        items: payload.items,
        presented_candidate_ids: payload.presentedCandidateIds,
        fact_key: payload.factKey ?? undefined,
        value: payload.value,
        synthesize_reply: payload.synthesizeReply,
        verbalize_with_llm: Boolean(payload.verbalizeWithLlm),
        idempotency_key: `lg-res-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      });
      if (activeCaseIdRef.current !== expectedCaseId) return null;
      setActiveCase(res.case);
      setLastWorkflowStep(res);
      await refreshWorkflowState(expectedCaseId);
      if (res.response_text) {
        setLastSpokenText(res.response_text);
      }
      if (res.audio_base64 && res.audio_mime_type) {
        setLastSpokenAudioUrl(`data:${res.audio_mime_type};base64,${res.audio_base64}`);
      }
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const generateReadinessPdf = async (
    packId: string,
    languageCode?: string,
  ): Promise<GenerateReadinessPdfResponse | null> => {
    if (!authToken || !activeCase) return null;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.generateReadinessPdf(
        authToken,
        activeCase.case_id,
        packId,
        languageCode || selectedLanguage,
      );
      setActiveCase(res.case);
      return res;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const downloadReadinessPdf = async (
    packId: string,
    historical = false,
  ): Promise<boolean> => {
    if (!authToken || !activeCase) return false;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const { blob, filename } = await regreadyApi.downloadReadinessPdfBlob(
        authToken,
        activeCase.case_id,
        packId,
        historical,
      );
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
      return true;
    } catch (err) {
      handleApiFailure(err);
      return false;
    } finally {
      setCaseLoading(false);
    }
  };

  const toSummary = (agg: BusinessCaseAggregate): CaseSummaryResponse => {
    const latestPack = agg.packs.length > 0 ? agg.packs[agg.packs.length - 1] : null;
    return {
      case_id: agg.case_id,
      case_code: agg.case_code,
      business_name: agg.business_name,
      journey_id: agg.journey_id,
      journey_version: agg.journey_version,
      is_synthetic: agg.is_synthetic,
      preferred_language: agg.preferred_language,
      case_revision: agg.case_revision,
      status: agg.status,
      evaluated_pathway: agg.evaluated_pathway,
      readiness_outcome: latestPack ? latestPack.readiness_outcome : null,
    };
  };

  const requestEscalation = async (payload: {
    trigger_reason?: string;
    summary: string;
    unresolved_items?: string[];
  }): Promise<BusinessCaseAggregate | null> => {
    if (!authToken || !activeCase) return null;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.requestEscalation(authToken, activeCase.case_id, {
        expected_revision: activeCase.case_revision,
        trigger_reason: payload.trigger_reason || "user_requested",
        summary: payload.summary,
        unresolved_items: payload.unresolved_items,
      });
      setActiveCase(res.case);
      const summary = toSummary(res.case);
      setCases((prev) => prev.map((c) => (c.case_id === res.case.case_id ? summary : c)));
      return res.case;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const respondToEscalation = async (payload: {
    escalationId: string;
    clarificationResponse: string;
  }): Promise<BusinessCaseAggregate | null> => {
    if (!authToken || !activeCase) return null;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const res = await regreadyApi.respondToEscalation(
        authToken,
        activeCase.case_id,
        payload.escalationId,
        {
          expected_revision: activeCase.case_revision,
          clarification_response: payload.clarificationResponse,
        },
      );
      setActiveCase(res.case);
      const summary = toSummary(res.case);
      setCases((prev) => prev.map((c) => (c.case_id === res.case.case_id ? summary : c)));
      return res.case;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const executeEvaluationRun = async (payload?: {
    run_label?: string;
    suites?: string[];
  }): Promise<EvaluationRunRecord | null> => {
    if (!authToken || !canExecuteEvaluation) return null;
    setCaseLoading(true);
    setCaseError(null);
    try {
      const created = await regreadyApi.executeEvaluationRun(authToken, payload || {});
      const refreshed = await regreadyApi.getEvaluationRuns(authToken);
      setEvaluationDashboard(refreshed);
      return created;
    } catch (err) {
      handleApiFailure(err);
      return null;
    } finally {
      setCaseLoading(false);
    }
  };

  const downloadEvaluationReport = async (
    runId: string,
    format: "json" | "csv",
  ): Promise<void> => {
    if (!authToken) return;
    try {
      const blob = await regreadyApi.exportEvaluationRunBlob(authToken, runId, format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `regready-eval-${runId}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      handleApiFailure(err);
    }
  };

  return (
    <AppStateContext.Provider
      value={{
        selectedLanguage,
        setSelectedLanguage,
        languages,
        servicesHealth,
        providerStatus,
        manifest,
        evaluationDashboard: evaluationForbidden ? null : evaluationDashboard,
        evaluationForbidden,
        canExecuteEvaluation,
        executeEvaluationRun,
        downloadEvaluationReport,
        backendReachable,
        backendError,
        refreshBackendState,
        probeLiveProviders,
        authToken,
        staffRole,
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
        evaluateActiveCase,
        switchLanguage,
        submitVoiceTurn,
        submitTextTurn,
        confirmCandidates,
        speakText,
        lastVoiceTurn,
        lastConfirmationTurn,
        lastSpokenAudioUrl,
        lastSpokenText,
        sources,
        ocrCapabilities,
        knowledgeBenchmarks,
        refreshSources,
        uploadAndExtractDocument,
        resolveDocumentExtraction,
        queryKnowledge,
        workflowState,
        lastWorkflowStep,
        refreshWorkflowState,
        runWorkflowTextTurn,
        runWorkflowVoiceTurn,
        resumeWorkflow,
        generateReadinessPdf,
        downloadReadinessPdf,
        requestEscalation,
        respondToEscalation,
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
