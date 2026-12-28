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
  }, [loadOverview]);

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

  const runEval = async () => {
    if (!authToken) return;
    const res = await fetch(`${API_BASE}/admin/voice-research/evaluate`, {
      method: "POST",
      headers: { Authorization: `Bearer ${authToken}` },
    });
    const data = await res.json();
    if (!res.ok) {
      setErrorMsg(data?.error?.message || "Evaluation failed.");
      return;
    }
    setStatusMsg(`Human evaluation status: ${data.cohort?.status}`);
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
            <Button size="sm" onClick={() => void createInvite()}>
              Create Invitation
            </Button>
            <Button size="sm" variant="secondary" onClick={() => void runEval()}>
              Run Human Evaluation Check
            </Button>
          </div>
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
