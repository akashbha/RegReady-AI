import { useCallback, useEffect, useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

const API_BASE = "/api/v1";

interface OverviewData {
  total_expected_recordings: number;
  collected_recordings: number;
  valid_recordings: number;
  rejected_recordings: number;
  remaining_recordings: number;
  active_participants: number;
  completed_participants: number;
  evaluated_recordings: number;
  human_evaluation_status: string;
  language_distribution: Record<string, number>;
  acoustic_distribution: Record<string, number>;
  participants: Array<{
    speaker_label: string;
    split: string;
    language_codes: string[];
    status: string;
    consent_completed: boolean;
    assigned_count: number;
    submitted_count: number;
  }>;
}

export function AdminVoiceResearchPage() {
  const { authToken } = useAppState();
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [speakerLabel, setSpeakerLabel] = useState("SPK-01");
  const [split, setSplit] = useState<"dev" | "held_out">("dev");
  const [langCode, setLangCode] = useState("en-IN");
  const [promptIds, setPromptIds] = useState("VB-EN-01,VB-EN-02");
  const [lastToken, setLastToken] = useState<string | null>(null);
  const [allocations, setAllocations] = useState<
    Array<{
      speaker_label: string;
      split: "dev" | "held_out";
      language_codes: string[];
      utterance_ids: string[];
    }>
  >([]);
  const [evalPreview, setEvalPreview] = useState<{
    eligible_recordings: number;
    status: string;
  } | null>(null);
  const [confirmLiveEval, setConfirmLiveEval] = useState(false);

  const loadOverview = useCallback(async () => {
    if (!authToken) return;
    setErrorMsg(null);
    const res = await fetch(`${API_BASE}/admin/voice-research/overview`, {
      headers: { Authorization: `Bearer ${authToken}` },
    });
    if (!res.ok) {
      setErrorMsg("Administrator authorization required (HTTP 403).");
      return;
    }
    setOverview(await res.json());
  }, [authToken]);

  useEffect(() => {
    void loadOverview();
    if (!authToken) return;
    void fetch(`${API_BASE}/admin/voice-research/allocations`, {
      headers: { Authorization: `Bearer ${authToken}` },
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.allocations) setAllocations(d.allocations);
      })
      .catch(() => undefined);
  }, [loadOverview, authToken]);

  const applyPresetSpeaker = (spk: string) => {
    setSpeakerLabel(spk);
    const match = allocations.find((a) => a.speaker_label === spk);
    if (match) {
      setSplit(match.split);
      if (match.language_codes[0]) setLangCode(match.language_codes[0]);
      setPromptIds(match.utterance_ids.join(","));
    }
  };

  const fetchPreview = async () => {
    if (!authToken) return;
    const res = await fetch(`${API_BASE}/admin/voice-research/evaluate/preview`, {
      headers: { Authorization: `Bearer ${authToken}` },
    });
    if (res.ok) setEvalPreview(await res.json());
  };

  const createInvite = async () => {
    if (!authToken) return;
    setErrorMsg(null);
    setStatusMsg(null);
    const res = await fetch(`${API_BASE}/admin/voice-research/invitations`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${authToken}`,
      },
      body: JSON.stringify({
        speaker_label: speakerLabel.trim(),
        split,
        language_codes: [langCode],
        utterance_ids: promptIds
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        expires_in_hours: 72,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setErrorMsg(data?.error?.message || "Failed to create invitation.");
      return;
    }
    setLastToken(data.invitation_token);
    setStatusMsg(`Invitation created for ${data.speaker_label} (${data.assigned_count} prompts).`);
    void loadOverview();
  };

  const runEval = async (live: boolean) => {
    if (!authToken) return;
    if (live && !confirmLiveEval) {
      setErrorMsg("Please confirm provider processing before initiating live evaluation.");
      return;
    }
    const res = await fetch(`${API_BASE}/admin/voice-research/evaluate?live=${live}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${authToken}` },
    });
    const data = await res.json();
    if (!res.ok) {
      setErrorMsg(data?.error?.message || "Evaluation failed.");
      return;
    }
    setStatusMsg(
      `Human evaluation (${live ? "live" : "dry-run"}) status: ${data.cohort?.status} (eligible=${data.preview?.eligible_recordings ?? 0})`,
    );
    void loadOverview();
  };

  return (
    <div className="space-y-6">
      <Alert variant="neutral">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-semibold text-ink">Voice Research Administration</p>
            <p className="mt-1 text-xs text-ink-muted">
              Manage anonymous participant invitations, track canonical 66-prompt coverage, and
              initiate human speech evaluation.
            </p>
          </div>
          <Badge variant="warning">Admin Restricted</Badge>
        </div>
      </Alert>

      {errorMsg && (
        <Alert variant="warning">
          <p className="text-xs font-medium text-ink">{errorMsg}</p>
        </Alert>
      )}
      {statusMsg && (
        <Alert variant="neutral">
          <p className="text-xs font-medium text-ink">{statusMsg}</p>
        </Alert>
      )}

      {overview && (
        <div className="grid gap-3 sm:grid-cols-4">
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-ink-muted">Expected / Collected</p>
              <p className="mt-1 text-xl font-semibold text-ink">
                {overview.collected_recordings} / {overview.total_expected_recordings}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-ink-muted">Valid / Rejected</p>
              <p className="mt-1 text-xl font-semibold text-forest">
                {overview.valid_recordings} / {overview.rejected_recordings}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-ink-muted">Active / Completed Speakers</p>
              <p className="mt-1 text-xl font-semibold text-ink">
                {overview.active_participants} / {overview.completed_participants}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-ink-muted">Evaluated Status</p>
              <p className="mt-1 text-sm font-semibold text-amber-700">
                {overview.human_evaluation_status}
              </p>
            </CardContent>
          </Card>
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Generate Private Volunteer Invitation</CardTitle>
          <CardDescription>
            Invitation tokens are hashed on the server and displayed only once below.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <div className="grid gap-3 sm:grid-cols-4">
            <input
              value={speakerLabel}
              onChange={(e) => setSpeakerLabel(e.target.value)}
              placeholder="SPK-01"
              className="rounded border border-hairline bg-white px-2.5 py-2 text-xs"
            />
            <select
              value={split}
              onChange={(e) => setSplit(e.target.value as "dev" | "held_out")}
              className="rounded border border-hairline bg-white px-2.5 py-2 text-xs"
            >
              <option value="dev">dev</option>
              <option value="held_out">held_out</option>
            </select>
            <select
              value={langCode}
              onChange={(e) => setLangCode(e.target.value)}
              className="rounded border border-hairline bg-white px-2.5 py-2 text-xs"
            >
              <option value="en-IN">en-IN</option>
              <option value="hi-IN">hi-IN</option>
              <option value="kn-IN">kn-IN</option>
            </select>
            <input
              value={promptIds}
              onChange={(e) => setPromptIds(e.target.value)}
              placeholder="VB-EN-01,VB-EN-02"
              className="rounded border border-hairline bg-white px-2.5 py-2 text-xs"
            />
          </div>
          <div className="flex flex-wrap gap-2">
            {allocations.length > 0 && (
              <select
                aria-label="Preset canonical speaker allocation"
                value={speakerLabel}
                onChange={(e) => applyPresetSpeaker(e.target.value)}
                className="rounded border border-hairline bg-white px-2.5 py-1.5 text-xs"
              >
                {allocations.map((a) => (
                  <option key={a.speaker_label} value={a.speaker_label}>
                    Preset: {a.speaker_label} ({a.split}, {a.language_codes.join("/")},{" "}
                    {a.utterance_ids.length} prompts)
                  </option>
                ))}
              </select>
            )}
            <Button size="sm" onClick={() => void createInvite()}>
              Create Invitation
            </Button>
            <Button size="sm" variant="secondary" onClick={() => void fetchPreview()}>
              Preview Eligible
            </Button>
            <Button size="sm" variant="secondary" onClick={() => void runEval(false)}>
              Dry-Run Validation
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={!confirmLiveEval}
              onClick={() => void runEval(true)}
            >
              Run Live Evaluation
            </Button>
          </div>
          <label className="flex items-center gap-2 text-xs text-ink-muted">
            <input
              type="checkbox"
              checked={confirmLiveEval}
              onChange={(e) => setConfirmLiveEval(e.target.checked)}
              className="h-3.5 w-3.5 accent-forest"
            />
            <span>
              I confirm live evaluation may send eligible consented recordings to Sarvam AI and the
              configured LLM provider.
            </span>
          </label>
          {evalPreview && (
            <p className="font-mono text-xs text-ink-muted">
              Evaluation preview: eligible={evalPreview.eligible_recordings} ({evalPreview.status})
            </p>
          )}
          {lastToken && (
            <div className="rounded border border-hairline bg-ivory p-3 font-mono text-xs break-all">
              One-time Invitation Token: {lastToken}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
