import { useState } from "react";
import { Mic, MicOff, Volume2 } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useAppState } from "@/context/AppStateContext";

export function VoiceWorkspacePage() {
  const { selectedLanguage, languages, servicesHealth, backendReachable } = useAppState();
  const [transcriptDraft, setTranscriptDraft] = useState("");
  const [textFallbackSubmitted, setTextFallbackSubmitted] = useState(false);

  const activeLang = languages.find((l) => l.code === selectedLanguage);
  const speechService = servicesHealth?.services.find((s) => s.service_name === "speech");
  const llmService = servicesHealth?.services.find((s) => s.service_name === "llm");
  const isSpeechConfigured = speechService?.status === "configured";

  return (
    <div className="space-y-6">
      {/* Focal voice capture stage */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>VaaniEngine voice capture</CardTitle>
            <Badge variant={isSpeechConfigured ? "satisfied" : "warning"}>
              Sarvam speech: {speechService?.status || "checking"}
            </Badge>
          </div>
          <CardDescription>
            Speak in {activeLang ? `${activeLang.display_name} (${activeLang.native_name})` : selectedLanguage}{" "}
            or code-mixed speech. Decision-critical numbers always pause for transcript review and
            explicit confirmation before rules execute.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="flex flex-col items-start gap-4 rounded-lg border border-hairline bg-sage/60 p-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <p className="text-sm font-semibold text-ink">Primary voice control</p>
              <p className="text-xs text-ink-muted">
                {isSpeechConfigured
                  ? "Sarvam API key detected. Live STT/TTS pipeline connects in Phase 3."
                  : "Sarvam API key is not configured. Microphone capture stays disabled until SARVAM_API_KEY is supplied; use text fallback below."}
              </p>
            </div>
            <Button
              type="button"
              size="lg"
              disabled={!isSpeechConfigured}
              className="w-full min-h-[64px] rounded-full px-7 sm:w-auto"
              aria-label="Record speech input"
            >
              {isSpeechConfigured ? <Mic className="h-5 w-5" /> : <MicOff className="h-5 w-5" />}
              <span>{isSpeechConfigured ? "Record voice input" : "Speech API unconfigured"}</span>
            </Button>
          </div>

          {/* Transcript correction & text fallback */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="transcript-draft" className="text-sm font-semibold text-ink">
                Transcript review and text fallback
              </label>
              <span className="font-mono text-xs text-ink-muted">{selectedLanguage}</span>
            </div>
            <Textarea
              id="transcript-draft"
              value={transcriptDraft}
              onChange={(e) => {
                setTranscriptDraft(e.target.value);
                setTextFallbackSubmitted(false);
              }}
              placeholder="Type or edit business details here (for example: turnover, employee count, premises type). Phase 3 connects structured fact extraction."
            />
            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <p className="text-xs text-ink-muted">
                LLM extraction status: {llmService?.status || "checking"} (Phase 3 target).
              </p>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={!isSpeechConfigured}
                  aria-label="Play audio prompt"
                >
                  <Volume2 className="h-4 w-4" />
                  <span>Play prompt</span>
                </Button>
                <Button
                  type="button"
                  disabled={!transcriptDraft.trim()}
                  onClick={() => setTextFallbackSubmitted(true)}
                >
                  Save draft locally
                </Button>
              </div>
            </div>
          </div>

          {textFallbackSubmitted && (
            <Alert variant="neutral">
              Draft text stored in browser state for inspection. Persistence and candidate fact
              extraction activate once Phase 2 context storage and Phase 3 extraction APIs are
              wired.
            </Alert>
          )}
        </CardContent>
      </Card>

      {/* Live external integration readiness table */}
      <Card>
        <CardHeader>
          <CardTitle>Transparent backend service state</CardTitle>
          <CardDescription>
            Live readiness reported directly by FastAPI without placeholder fallbacks.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {backendReachable && servicesHealth ? (
            <ul className="divide-y divide-hairline">
              {servicesHealth.services.map((svc) => (
                <li
                  key={svc.service_name}
                  className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="text-sm font-semibold text-ink">
                      {svc.service_name}{" "}
                      <span className="font-mono text-xs font-normal text-ink-muted">
                        ({svc.provider})
                      </span>
                    </p>
                    <p className="text-xs text-ink-muted">{svc.detail}</p>
                  </div>
                  <Badge variant={svc.status === "configured" ? "satisfied" : "warning"}>
                    {svc.status}
                  </Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-ink-muted">
              Waiting for backend connection on <span className="font-mono">/api/v1/health/services</span>.
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
