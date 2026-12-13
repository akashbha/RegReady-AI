export interface ServiceStatusItem {
  service_name: string;
  provider: string;
  status: "configured" | "unconfigured" | "degraded";
  detail: string;
  required_env_vars: string[];
}

export interface ServicesHealthSummary {
  overall_mode: string;
  synthetic_fixtures_enabled: boolean;
  organizer_journey_confirmed: boolean;
  services: ServiceStatusItem[];
}

export interface LanguageOption {
  code: string;
  display_name: string;
  native_name: string;
  sarvam_supported: boolean;
}

export interface ModuleStatusEntry {
  module_id: string;
  name: string;
  package: string;
  phase1_state: string;
  target_phase: string;
  responsibility: string;
}

export interface SourceManifestEntry {
  source_code: string;
  title: string;
  issuing_authority: string;
  version_label: string;
  is_synthetic: boolean;
  ingestion_status: string;
}

export interface SystemManifestResponse {
  phase: string;
  watermark_text: string;
  workflow_nodes: string[];
  modules: ModuleStatusEntry[];
  source_manifest: SourceManifestEntry[];
}

export interface EvaluationRunRecord {
  run_id: string;
  run_label: string;
  suite_name: string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  metrics: Record<string, unknown>;
  started_at: string;
  completed_at: string | null;
}

export interface EvaluationDashboardResponse {
  metrics_available: boolean;
  status_note: string;
  runs: EvaluationRunRecord[];
}

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

async function fetchJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(`Backend request to ${path} failed with HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

export const regreadyApi = {
  getServicesHealth: () => fetchJson<ServicesHealthSummary>("/api/v1/health/services"),
  getLanguages: () => fetchJson<LanguageOption[]>("/api/v1/languages"),
  getSystemManifest: () => fetchJson<SystemManifestResponse>("/api/v1/system/manifest"),
  getEvaluationRuns: () => fetchJson<EvaluationDashboardResponse>("/api/v1/evaluation/runs"),
};
