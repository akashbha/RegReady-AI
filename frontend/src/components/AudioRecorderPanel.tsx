import { useCallback, useEffect, useRef, useState } from "react";
import { Mic, MicOff, Send, Square, Trash2 } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

interface AudioRecorderPanelProps {
  disabled: boolean;
  isUploading: boolean;
  maxDurationSeconds: number;
  selectedLanguage: string;
  onSubmitAudio: (blob: Blob, filename: string, durationSeconds: number) => Promise<void>;
  onCancelInFlight: () => void;
}

const MIME_CANDIDATES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/mp4",
];

function pickSupportedMime(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  if (typeof MediaRecorder.isTypeSupported !== "function") return "audio/webm";
  for (const mime of MIME_CANDIDATES) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return null;
}

function extensionForMime(mime: string): string {
  if (mime.includes("ogg")) return "ogg";
  if (mime.includes("mp4")) return "m4a";
  if (mime.includes("wav")) return "wav";
  return "webm";
}

export function AudioRecorderPanel({
  disabled,
  isUploading,
  maxDurationSeconds,
  selectedLanguage,
  onSubmitAudio,
  onCancelInFlight,
}: AudioRecorderPanelProps) {
  const [consentAccepted, setConsentAccepted] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [durationSec, setDurationSec] = useState(0);
  const [audioLevel, setAudioLevel] = useState(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [recordedBlob, setRecordedBlob] = useState<Blob | null>(null);
  const [recordedMime, setRecordedMime] = useState<string>("audio/webm");
  const [recorderError, setRecorderError] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const animFrameRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const startTimeRef = useRef<number>(0);
  const cancelledRef = useRef<boolean>(false);

  const browserSupported =
    typeof navigator !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia &&
    typeof MediaRecorder !== "undefined";

  const stopHardwareStreams = useCallback(() => {
    if (animFrameRef.current !== null) {
      window.cancelAnimationFrame(animFrameRef.current);
      animFrameRef.current = null;
    }
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (audioContextRef.current) {
      void audioContextRef.current.close().catch(() => {});
      audioContextRef.current = null;
    }
    setAudioLevel(0);
  }, []);

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        mediaRecorderRef.current.stop();
      }
      stopHardwareStreams();
    };
  }, [stopHardwareStreams]);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  const stopRecording = useCallback(() => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    }
    setIsRecording(false);
    stopHardwareStreams();
  }, [stopHardwareStreams]);

  const startRecording = async () => {
    setRecorderError(null);
    if (!browserSupported) {
      setRecorderError(
        "Browser audio capture (MediaRecorder) is unavailable here. Please use text fallback below.",
      );
      return;
    }
    const chosenMime = pickSupportedMime();
    if (!chosenMime) {
      setRecorderError(
        "No compatible audio recording format is supported by this browser. Use text fallback below.",
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      cancelledRef.current = false;
      chunksRef.current = [];
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
        setPreviewUrl(null);
      }
      setRecordedBlob(null);

      // Web Audio analyser for real-time microphone level bar (visual feedback only)
      try {
        const ctx = new AudioContext();
        audioContextRef.current = ctx;
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        const dataArray = new Uint8Array(analyser.fftSize);

        const updateMeter = () => {
          analyser.getByteTimeDomainData(dataArray);
          let sumSq = 0;
          for (let i = 0; i < dataArray.length; i += 1) {
            const norm = (dataArray[i] - 128) / 128;
            sumSq += norm * norm;
          }
          const rms = Math.sqrt(sumSq / dataArray.length);
          setAudioLevel(Math.min(1, rms * 4));
          animFrameRef.current = window.requestAnimationFrame(updateMeter);
        };
        animFrameRef.current = window.requestAnimationFrame(updateMeter);
      } catch {
        // Level meter optional if AudioContext blocked
      }

      const recorder = new MediaRecorder(stream, { mimeType: chosenMime });
      mediaRecorderRef.current = recorder;
      setRecordedMime(chosenMime);
      startTimeRef.current = Date.now();
      setDurationSec(0);
      setIsRecording(true);

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) {
          chunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = () => {
        stopHardwareStreams();
        if (cancelledRef.current) {
          chunksRef.current = [];
          return;
        }
        const elapsed = Math.max(0.1, (Date.now() - startTimeRef.current) / 1000);
        const blob = new Blob(chunksRef.current, { type: chosenMime });
        if (blob.size === 0) {
          setRecorderError("Captured audio was empty. Try speaking again or use text fallback.");
          return;
        }
        setDurationSec(elapsed);
        setRecordedBlob(blob);
        setPreviewUrl(URL.createObjectURL(blob));
      };

      recorder.start(250);
      timerRef.current = window.setInterval(() => {
        const elapsed = (Date.now() - startTimeRef.current) / 1000;
        setDurationSec(elapsed);
        if (elapsed >= maxDurationSeconds) {
          stopRecording();
        }
      }, 200);
    } catch (err) {
      stopHardwareStreams();
      const name = err instanceof DOMException ? err.name : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        setRecorderError(
          "Microphone permission was denied. Enable microphone access in browser settings or use text fallback.",
        );
      } else if (name === "NotFoundError") {
        setRecorderError("No microphone input device detected. Use text fallback below.");
      } else {
        setRecorderError("Could not start microphone recording. Use text fallback below.");
      }
    }
  };

  const cancelRecording = () => {
    cancelledRef.current = true;
    if (isRecording) {
      stopRecording();
    }
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
    }
    setRecordedBlob(null);
    setDurationSec(0);
    onCancelInFlight();
  };

  const formattedTimer = `00:${String(Math.min(59, Math.floor(durationSec))).padStart(2, "0")}`;

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-hairline bg-sage/60 p-4 space-y-3">
        <label className="flex items-start gap-2.5 text-xs text-ink">
          <input
            type="checkbox"
            checked={consentAccepted}
            onChange={(e) => setConsentAccepted(e.target.checked)}
            className="mt-0.5"
          />
          <span>
            I consent to transient microphone recording and understand speech/text is processed by
            configured external Sarvam AI and Google Gemini providers for fictional prototype use.
            Raw audio is deleted after processing.
          </span>
        </label>

        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1">
            <p className="text-sm font-semibold text-ink">
              {isRecording
                ? `Recording (${formattedTimer} / ${maxDurationSeconds}s)`
                : "Turn-based microphone capture"}
            </p>
            <p className="text-xs text-ink-muted">
              Target language: <span className="font-mono">{selectedLanguage}</span> · Audio meter
              shows signal energy only (not transcription accuracy).
            </p>
            {/* Live audio level visualizer */}
            <div
              aria-label="Live microphone input level"
              className="mt-1.5 h-2.5 w-full max-w-[260px] overflow-hidden rounded-full bg-hairline"
            >
              <div
                className="h-full bg-forest transition-[width] duration-75"
                style={{ width: `${Math.round(audioLevel * 100)}%` }}
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {!isRecording ? (
              <Button
                type="button"
                size="lg"
                disabled={disabled || isUploading || !consentAccepted || !browserSupported}
                onClick={() => void startRecording()}
                className="w-full min-h-[64px] rounded-full px-7 sm:w-auto"
                aria-label="Record speech input"
              >
                {disabled ? <MicOff className="h-5 w-5" /> : <Mic className="h-5 w-5" />}
                <span>
                  {disabled ? "Speech API unconfigured" : "Record voice input"}
                </span>
              </Button>
            ) : (
              <Button
                type="button"
                size="lg"
                variant="destructive"
                onClick={stopRecording}
                className="w-full min-h-[64px] rounded-full px-7 sm:w-auto"
                aria-label="Stop recording"
              >
                <Square className="h-5 w-5" />
                <span>Stop ({formattedTimer})</span>
              </Button>
            )}

            {(isRecording || recordedBlob || isUploading) && (
              <Button
                type="button"
                variant="outline"
                onClick={cancelRecording}
                aria-label="Cancel recording"
              >
                <Trash2 className="h-4 w-4" />
                <span>Cancel</span>
              </Button>
            )}
          </div>
        </div>
      </div>

      {recorderError && <Alert variant="danger">{recorderError}</Alert>}

      {previewUrl && recordedBlob && (
        <div className="flex flex-col gap-3 rounded-lg border border-hairline bg-ivory p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1 flex-1">
            <p className="text-xs font-semibold text-ink">
              Recorded audio preview ({durationSec.toFixed(1)}s,{" "}
              {Math.round(recordedBlob.size / 1024)} KB)
            </p>
            <audio controls src={previewUrl} className="w-full" />
          </div>
          <Button
            type="button"
            disabled={isUploading || disabled}
            onClick={() =>
              void onSubmitAudio(
                recordedBlob,
                `turn.${extensionForMime(recordedMime)}`,
                durationSec,
              )
            }
          >
            <Send className="h-4 w-4" />
            <span>{isUploading ? "Transcribing & extracting..." : "Send voice turn"}</span>
          </Button>
        </div>
      )}
    </div>
  );
}
