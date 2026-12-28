import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

interface VolunteerAssignment {
  assignment_id: string;
  utterance_id: string;
  language_code: string;
  script_variant: string;
  reference_transcript: string;
  acoustic_condition: string;
  noisy: boolean;
  status: string;
}

interface VolunteerSession {
  speaker_label: string;
  language_codes: string[];
  consent_completed: boolean;
  participant_status: string;
  total_assigned: number;
  submitted_count: number;
  estimated_minutes: number;
  assignments: VolunteerAssignment[];
}

const API_BASE = "/api/v1";

function detectSupportedMime(): string {
  if (typeof MediaRecorder === "undefined") return "";
  for (const candidate of [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
  ]) {
    if (MediaRecorder.isTypeSupported(candidate)) return candidate;
  }
  return "";
}

export function VoiceResearchPortalPage() {
  const location = useLocation();
  const navigate = useNavigate();

  const [inviteToken, setInviteToken] = useState("");
  const [session, setSession] = useState<VolunteerSession | null>(null);
  const [step, setStep] = useState<"welcome" | "consent" | "mic" | "record" | "complete">(
    location.pathname.endsWith("/complete") ? "complete" : "welcome",
  );
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Explicit independent consent checkboxes (NONE preselected)
  const [cAge, setCAge] = useState(false);
  const [cVol, setCVol] = useState(false);
  const [cUsage, setCUsage] = useState(false);
  const [cExtAI, setCExtAI] = useState(false);
  const [cFict, setCFict] = useState(false);
  const [cWithdraw, setCWithdraw] = useState(false);

  // Mic & recording state (never auto-activated before consent)
  const [micReady, setMicReady] = useState(false);
  const [micStatus, setMicStatus] = useState<string>("Not tested yet");
  const [activeIdx, setActiveIdx] = useState(0);
  const [recState, setRecState] = useState<
    "ready" | "recording" | "playback" | "uploading" | "submitted" | "failed"
  >("ready");
  const [elapsedSec, setElapsedSec] = useState(0);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const recordedBlobRef = useRef<Blob | null>(null);
  const mediaRecRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  const releaseMic = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaRecRef.current && mediaRecRef.current.state !== "inactive") {
      mediaRecRef.current.stop();
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      releaseMic();
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [releaseMic, blobUrl]);

  const loadSession = async () => {
    setErrorMsg(null);
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/voice-research/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ invitation_token: inviteToken.trim() }),
      });
      const data = await res.json();
      if (!res.ok) {
        setErrorMsg(data?.error?.message || "Invalid or expired invitation.");
        return;
      }
      setSession(data);
      if (data.participant_status === "completed") {
        setStep("complete");
      } else if (data.consent_completed) {
        setStep("mic");
      } else {
        setStep("consent");
      }
    } catch {
      setErrorMsg("Unable to reach the research portal backend.");
    } finally {
      setBusy(false);
    }
  };

  const submitConsent = async () => {
    setErrorMsg(null);
    if (!(cAge && cVol && cUsage && cExtAI && cFict && cWithdraw)) {
      setErrorMsg("All six independent confirmations are required before continuing.");
      return;
    }
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/voice-research/consent`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Invitation-Token": inviteToken.trim(),
        },
        body: JSON.stringify({
          age_18_plus: cAge,
          voluntary: cVol,
          usage_understood: cUsage,
          external_ai_disclosure: cExtAI,
          fictional_data_only: cFict,
          withdrawal_understood: cWithdraw,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setErrorMsg(data?.error?.message || "Consent submission failed.");
        return;
      }
      setStep("mic");
      navigate("/research/voice/session");
    } catch {
      setErrorMsg("Network error submitting consent.");
    } finally {
      setBusy(false);
    }
  };

  const testMicrophone = async () => {
    setErrorMsg(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setMicStatus("Microphone API unavailable in this browser (HTTPS required in production).");
      return;
    }
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach((t) => t.stop());
      setMicReady(true);
      setMicStatus("Microphone ready. Test audio is never uploaded.");
    } catch {
      setMicReady(false);
      setMicStatus("Microphone permission denied. Please allow access and retry.");
    }
  };

  const startRecording = async () => {
    setErrorMsg(null);
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = s;
      const mime = detectSupportedMime();
      const mr = mime ? new MediaRecorder(s, { mimeType: mime }) : new MediaRecorder(s);
      chunksRef.current = [];
      mr.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      mr.onstop = () => {
        const type = mr.mimeType || mime || "audio/webm";
        const blob = new Blob(chunksRef.current, { type });
        recordedBlobRef.current = blob;
        if (blobUrl) URL.revokeObjectURL(blobUrl);
        setBlobUrl(URL.createObjectURL(blob));
        setRecState("playback");
        s.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      };
      mediaRecRef.current = mr;
      mr.start();
      setElapsedSec(0);
      setRecState("recording");
      timerRef.current = window.setInterval(() => setElapsedSec((v) => v + 1), 1000);
    } catch {
      setErrorMsg("Could not start recording. Check microphone permissions.");
      setRecState("failed");
    }
  };

  const stopRecording = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaRecRef.current && mediaRecRef.current.state !== "inactive") {
      mediaRecRef.current.stop();
    }
  };

  const submitRecording = async () => {
    if (!session || !recordedBlobRef.current) return;
    const current = session.assignments[activeIdx];
    if (!current) return;
    setRecState("uploading");
    setErrorMsg(null);
    try {
      const blob = recordedBlobRef.current;
      const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
      const fd = new FormData();
      fd.append("assignment_id", current.assignment_id);
      fd.append("idempotency_key", `${current.assignment_id}-${Date.now()}`);
      fd.append("audio_file", blob, `${session.speaker_label}_${current.utterance_id}.${ext}`);

      const res = await fetch(`${API_BASE}/voice-research/recordings`, {
        method: "POST",
        headers: { "X-Invitation-Token": inviteToken.trim() },
        body: fd,
      });
      const data = await res.json();
      if (!res.ok) {
        setErrorMsg(data?.error?.message || "Upload failed validation.");
        setRecState("failed");
        return;
      }
      setRecState("submitted");
      recordedBlobRef.current = null;
      if (blobUrl) {
        URL.revokeObjectURL(blobUrl);
        setBlobUrl(null);
      }
      const nextIdx = activeIdx + 1;
      if (nextIdx >= session.assignments.length) {
        setStep("complete");
        navigate("/research/voice/complete");
      } else {
        setActiveIdx(nextIdx);
        setRecState("ready");
      }
    } catch {
      setErrorMsg("Upload interrupted. Please retry.");
      setRecState("failed");
    }
  };

  const withdrawParticipation = async () => {
    if (!inviteToken.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/voice-research/withdraw`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Invitation-Token": inviteToken.trim(),
        },
        body: JSON.stringify({ reason_code: "participant_requested" }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setErrorMsg(
          data?.error?.message ||
            "Withdrawal could not be completed. Please retry or contact the study administrator.",
        );
        return;
      }
      setSession(null);
      setInviteToken("");
      setStep("welcome");
      setErrorMsg(
        `Participation withdrawn (${data.audio_objects_deleted ?? 0} stored recording(s) deleted).`,
      );
    } catch {
      setErrorMsg("Network error while withdrawing participation. Stored recordings were not confirmed deleted.");
    } finally {
      setBusy(false);
    }
  };

  const currentPrompt = session?.assignments[activeIdx];

  return (
    <div className="mx-auto max-w-2xl space-y-6 pb-8">
      <Alert variant="neutral">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-semibold text-ink">RegReady AI — Voice Research Programme</p>
            <p className="mt-1 text-xs text-ink-muted">
              Consenting adult volunteers only. Fictional MSME sentences only. Zero real Aadhaar,
              PAN, or personal business data.
            </p>
          </div>
          <Badge variant="warning">SYNTHETIC-MSME-REG-2026</Badge>
        </div>
      </Alert>

      {errorMsg && (
        <Alert variant="warning">
          <p className="text-xs font-medium text-ink">{errorMsg}</p>
        </Alert>
      )}

      {step === "welcome" && (
        <Card>
          <CardHeader>
            <CardTitle>Welcome to the Multilingual Voice Study</CardTitle>
            <CardDescription>
              Help evaluate English, Hindi, Kannada, and code-mixed speech recognition on fictional
              business scenarios. No personal names or emails are requested.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <label htmlFor="vr-invite-token" className="text-sm font-medium text-ink">
                Private Invitation Code
              </label>
              <input
                id="vr-invite-token"
                type="password"
                value={inviteToken}
                onChange={(e) => setInviteToken(e.target.value)}
                placeholder="Paste your invitation code"
                className="w-full rounded-md border border-hairline bg-white px-3 py-2 text-sm text-ink"
              />
            </div>
            <Button
              disabled={busy || inviteToken.trim().length < 8}
              onClick={() => void loadSession()}
              className="w-full sm:w-auto"
            >
              {busy ? "Checking invitation..." : "Get Started"}
            </Button>
          </CardContent>
        </Card>
      )}

      {step === "consent" && session && (
        <Card>
          <CardHeader>
            <CardTitle>Informed Consent ({session.speaker_label})</CardTitle>
            <CardDescription>
              Assigned sentences: {session.total_assigned} (~{session.estimated_minutes} min) ·
              Languages: {session.language_codes.join(", ")}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {[
              { id: "c-age", checked: cAge, set: setCAge, label: "I am 18 years of age or older." },
              {
                id: "c-vol",
                checked: cVol,
                set: setCVol,
                label: "I voluntarily agree to participate in this voice research study.",
              },
              {
                id: "c-use",
                checked: cUsage,
                set: setCUsage,
                label: "I understand how my voice recording will be used for benchmark evaluation.",
              },
              {
                id: "c-ext",
                checked: cExtAI,
                set: setCExtAI,
                label:
                  "I understand approved external speech/AI providers (Sarvam AI and configured LLM) may process my audio and transcript.",
              },
              {
                id: "c-fic",
                checked: cFict,
                set: setCFict,
                label: "I will speak only fictional business information (zero real PII).",
              },
              {
                id: "c-wd",
                checked: cWithdraw,
                set: setCWithdraw,
                label: "I understand how to withdraw my participation and request deletion.",
              },
            ].map((item) => (
              <label key={item.id} className="flex items-start gap-2.5 text-ink">
                <input
                  id={item.id}
                  type="checkbox"
                  checked={item.checked}
                  onChange={(e) => item.set(e.target.checked)}
                  className="mt-1 h-4 w-4 accent-forest"
                />
                <span>{item.label}</span>
              </label>
            ))}
            <div className="flex flex-wrap gap-2 pt-3">
              <Button disabled={busy} onClick={() => void submitConsent()}>
                Accept &amp; Continue
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  setSession(null);
                  setStep("welcome");
                }}
              >
                Decline &amp; Exit
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {step === "mic" && (
        <Card>
          <CardHeader>
            <CardTitle>Microphone Setup</CardTitle>
            <CardDescription>
              Check your microphone before recording. Local test audio is never uploaded.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-sm text-ink-muted">{micStatus}</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={() => void testMicrophone()}>
                Test Microphone
              </Button>
              <Button disabled={!micReady} onClick={() => setStep("record")}>
                Begin Recording Session
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {step === "record" && session && currentPrompt && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Badge variant="neutral">{session.speaker_label}</Badge>
              <Badge variant="forest">
                {currentPrompt.language_code} ({currentPrompt.script_variant})
              </Badge>
              <Badge variant="warning">
                {activeIdx + 1} / {session.assignments.length}
              </Badge>
            </div>
            <CardDescription className="pt-2">
              Condition:{" "}
              {currentPrompt.noisy
                ? "Naturally noisy environment (light background noise)"
                : "Quiet room"}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <div className="rounded-lg border border-hairline bg-ivory p-5 text-center">
              <p className="text-lg font-semibold leading-relaxed text-ink">
                {currentPrompt.reference_transcript}
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-3">
              {recState === "ready" || recState === "failed" ? (
                <Button onClick={() => void startRecording()} className="min-h-12 px-6">
                  Start Recording
                </Button>
              ) : recState === "recording" ? (
                <Button variant="secondary" onClick={stopRecording} className="min-h-12 px-6">
                  Stop ({elapsedSec}s)
                </Button>
              ) : null}
              {blobUrl && recState === "playback" && (
                <>
                  <audio controls src={blobUrl} className="w-full" />
                  <Button onClick={() => void submitRecording()}>Submit &amp; Continue</Button>
                  <Button variant="secondary" onClick={() => setRecState("ready")}>
                    Re-record
                  </Button>
                </>
              )}
              {recState === "uploading" && <p className="text-sm text-ink-muted">Uploading...</p>}
            </div>
          </CardContent>
        </Card>
      )}

      {step === "complete" && (
        <Card>
          <CardHeader>
            <CardTitle>Thank You for Participating</CardTitle>
            <CardDescription>
              All assigned recordings were securely submitted under your anonymous reference{" "}
              {session?.speaker_label || "SPK"}.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <Button variant="secondary" disabled={busy} onClick={() => void withdrawParticipation()}>
              Withdraw &amp; Delete My Recordings
            </Button>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
