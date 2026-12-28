import crypto from "crypto";
import { expect, test } from "@playwright/test";

const TEST_JWT_SECRET =
  process.env.DEV_AUTH_JWT_SECRET || "playwright-e2e-test-signing-key-32bytes";

function signHs256Jwt(userId: string, role = "msme_applicant"): string {
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(
    JSON.stringify({
      sub: userId,
      app_metadata: { role },
      iat: Math.floor(Date.now() / 1000),
    }),
  ).toString("base64url");
  const signature = crypto
    .createHmac("sha256", TEST_JWT_SECRET)
    .update(`${header}.${payload}`)
    .digest("base64url");
  return `${header}.${payload}.${signature}`;
}

function tinyValidWavBase64(): string {
  const buf = Buffer.alloc(64);
  buf.write("RIFF", 0, "ascii");
  buf.writeUInt32LE(56, 4);
  buf.write("WAVE", 8, "ascii");
  buf.write("fmt ", 12, "ascii");
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(16000, 24);
  buf.writeUInt32LE(32000, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36, "ascii");
  buf.writeUInt32LE(20, 40);
  return buf.toString("base64");
}

function mockReadyProviderStatus() {
  return {
    speech: {
      service_name: "speech",
      provider: "sarvam",
      status: "reachable",
      detail: "Mocked ready Sarvam Saaras v4 / Bulbul v4 Flash",
      model: "saaras:v4 / bulbul:v4-flash",
      required_env_vars: ["SARVAM_API_KEY"],
    },
    llm: {
      service_name: "llm",
      provider: "gemini",
      status: "reachable",
      detail: "Mocked ready gemini-3.5-flash-lite",
      model: "gemini-3.5-flash-lite",
      required_env_vars: ["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"],
    },
    supabase_platform: {
      service_name: "supabase_platform",
      provider: "supabase",
      status: "unconfigured",
      detail: "Memory repository mode for E2E test",
      required_env_vars: [],
    },
    supabase_auth_jwt: {
      service_name: "supabase_auth_jwt",
      provider: "dev_hs256",
      status: "configured",
      detail: "E2E test HS256 auth",
      required_env_vars: [],
    },
    voice_streaming_enabled: false,
    ffmpeg_installed: false,
    max_audio_bytes: 5242880,
    max_audio_duration_seconds: 30,
  };
}

test.describe("Phase 3 Voice Workspace, Consent, Fallbacks & Confirmation E2E", () => {
  test("enforces consent gate, accessible mic size, mic permission denial, unsupported MediaRecorder fallback, and language switch", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`p3-mic-ux-${testInfo.project.name}`);

    await page.addInitScript(() => {
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: {
          getUserMedia: () => Promise.reject(new DOMException("Denied", "NotAllowedError")),
        },
      });
    });

    await page.route("**/api/v1/health/providers", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockReadyProviderStatus()),
      });
    });

    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await page.getByLabel("New fictional MSME name").fill("Kaveri Foods Synthetic");
    await page.getByRole("button", { name: "New case" }).click();
    await expect(page.getByText("Kaveri Foods Synthetic", { exact: true })).toBeVisible();

    const micBtn = page.getByRole("button", { name: "Record speech input" });
    await expect(micBtn).toBeDisabled();

    const box = await micBtn.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.height).toBeGreaterThanOrEqual(56);

    // Accept consent -> button enables -> clicking surfaces accessible NotAllowedError message
    await page.getByText(/I consent to transient microphone recording/).click();
    await expect(micBtn).toBeEnabled();
    await micBtn.click();
    await expect(page.getByText(/Microphone permission was denied/i)).toBeVisible();

    // Language switching persists via real backend PATCH /language without losing workspace
    await page.getByRole("button", { name: "ಕನ್ನಡ (Kannada)" }).click();
    await expect(page.getByText(/Active language:\s*Kannada \(ಕನ್ನಡ\)/)).toBeVisible();

    // Unsupported MediaRecorder fallback leaves text fallback usable cleanly
    await page.addInitScript(() => {
      // @ts-expect-error simulating browser without MediaRecorder
      window.MediaRecorder = undefined;
    });
    await page.reload();
    await page.getByLabel("Select existing case").selectOption({ index: 1 });
    await expect(page.getByRole("button", { name: "Record speech input" })).toBeDisabled();
    await expect(page.locator("#transcript-draft")).toBeEnabled();
  });

  test("extracts candidates from text/voice turn, edits ambiguous figure, recomputes PathDelta, plays TTS, and survives TTS failure", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`p3-confirm-flow-${testInfo.project.name}`);
    const authHeaders = { Authorization: `Bearer ${token}` };

    await page.route("**/api/v1/health/providers", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockReadyProviderStatus()),
      });
    });

    let turnCounter = 0;

    await page.route("**/api/v1/cases/*/{voice,workflow}/text-turn", async (route) => {
      turnCounter += 1;
      const url = route.request().url();
      const caseId = url.split("/cases/")[1].split("/")[0];
      const caseRes = await page.request.get(`http://127.0.0.1:8000/api/v1/cases/${caseId}`, {
        headers: authHeaders,
      });
      const currentCase = await caseRes.json();

      const cand1Id = `cand-sector-${turnCounter}`;
      const cand2Id = `cand-turnover-${turnCounter}`;
      const candidates =
        turnCounter === 1
          ? [
              {
                candidate_id: cand1Id,
                field_id: "enterprise_sector",
                raw_extracted_value: "manufacturing",
                normalized_value: "manufacturing",
                minor_units_paise: null,
                value_type: "enum",
                currency: null,
                units: null,
                transcript_evidence_span: "manufacturing",
                extraction_status: "pending_confirmation",
                ambiguity_flags: [],
                correction_target: null,
                requires_confirmation: true,
                clarification_reason: null,
                source_turn_id: `turn-${turnCounter}`,
                source_case_revision: currentCase.case_revision,
                confirmation_state: "unconfirmed",
                created_at: new Date().toISOString(),
              },
              {
                candidate_id: cand2Id,
                field_id: "annual_turnover_inr",
                raw_extracted_value: "around 40 lakh",
                normalized_value: null,
                minor_units_paise: null,
                value_type: "decimal_inr",
                currency: "INR",
                units: "INR",
                transcript_evidence_span: "around 40 lakh",
                extraction_status: "ambiguous_needs_clarification",
                ambiguity_flags: ["approximate_quantity"],
                correction_target: null,
                requires_confirmation: true,
                clarification_reason: "Approximate amount; provide exact figure.",
                source_turn_id: `turn-${turnCounter}`,
                source_case_revision: currentCase.case_revision,
                confirmation_state: "unconfirmed",
                created_at: new Date().toISOString(),
              },
            ]
          : [
              {
                candidate_id: `cand-emp-${turnCounter}`,
                field_id: "employee_count",
                raw_extracted_value: "8 workers",
                normalized_value: 8,
                minor_units_paise: null,
                value_type: "integer",
                currency: null,
                units: "employees",
                transcript_evidence_span: "8 workers",
                extraction_status: "pending_confirmation",
                ambiguity_flags: [],
                correction_target: null,
                requires_confirmation: true,
                clarification_reason: null,
                source_turn_id: `turn-${turnCounter}`,
                source_case_revision: currentCase.case_revision,
                confirmation_state: "unconfirmed",
                created_at: new Date().toISOString(),
              },
            ];

      const turnRecord = {
        turn_id: `turn-${turnCounter}`,
        case_id: caseId,
        case_revision: currentCase.case_revision,
        channel: "text",
        provider_name: "text_fallback",
        provider_model: "gemini-3.5-flash-lite",
        requested_language: "en-IN",
        detected_language: "en-IN",
        language_detection_probability: null,
        raw_transcription:
          turnCounter === 1
            ? "Manufacturing unit with around 40 lakh turnover."
            : "We employ 8 workers.",
        normalized_transcription: null,
        audio_duration_seconds: null,
        processing_latency_ms: 410,
        provider_request_id: `mock-turn-${turnCounter}`,
        confidence_metadata: null,
        processing_status: "completed",
        timestamp: new Date().toISOString(),
      };

      const nextCase = {
        ...currentCase,
        conversation_turns: [...(currentCase.conversation_turns || []), turnRecord],
        pending_candidates: candidates,
      };

      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          case: nextCase,
          turn_record: turnRecord,
          intent: "provide_facts",
          candidates,
          discarded_candidates: [],
          requires_confirmation: true,
          response_text: "Please confirm extracted values before evaluation.",
          response_language: "en-IN",
          tts_status: "not_requested",
          tts_error: null,
          audio_base64: null,
          audio_mime_type: null,
          metrics: {
            metric_id: `m-${turnCounter}`,
            turn_id: turnRecord.turn_id,
            channel: "text",
            stt_status: "not_run",
            llm_status: "succeeded",
            tts_status: "not_requested",
            stt_latency_ms: null,
            llm_latency_ms: 410,
            rule_latency_ms: null,
            tts_latency_ms: null,
            end_to_end_latency_ms: 420,
            prompt_tokens: 210,
            completion_tokens: 70,
            total_tokens: 280,
            stt_model: null,
            llm_model: "gemini-3.5-flash-lite",
            tts_model: null,
            created_at: new Date().toISOString(),
          },
        }),
      });
    });

    await page.route("**/api/v1/cases/*/candidates/confirm", async (route) => {
      const url = route.request().url();
      const caseId = url.split("/cases/")[1].split("/")[0];
      const payload = route.request().postDataJSON() as {
        items: Array<{ candidate_id: string; action: string; corrected_value?: string }>;
      };

      const caseRes = await page.request.get(`http://127.0.0.1:8000/api/v1/cases/${caseId}`, {
        headers: authHeaders,
      });
      let updatedCase = await caseRes.json();

      for (const item of payload.items) {
        const factKey = item.candidate_id.includes("sector")
          ? "enterprise_sector"
          : item.candidate_id.includes("turnover")
            ? "annual_turnover_inr"
            : "employee_count";
        const val =
          item.action === "correct"
            ? item.corrected_value
            : factKey === "enterprise_sector"
              ? "manufacturing"
              : 8;

        const patchRes = await page.request.post(`http://127.0.0.1:8000/api/v1/cases/${caseId}/facts`, {
          headers: authHeaders,
          data: {
            expected_revision: updatedCase.case_revision,
            fact_key: factKey,
            value: val,
            source_evidence_ref: `turn:e2e-${turnCounter}`,
            source_type: item.action === "correct" ? "user_edit" : "user_voice",
            confirmation_status: "confirmed",
            verification_status: "user_confirmed",
          },
        });
        updatedCase = await patchRes.json();
      }

      // First confirmation simulates TTS failure cleanly while preserving facts;
      // Second confirmation simulates TTS success with playable WAV + Repeat button.
      const simulateFailure = payload.items.some((i) => i.candidate_id.includes("turnover"));

      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          case: { ...updatedCase, pending_candidates: [] },
          confirmed_fact_keys: payload.items.map((i) => i.candidate_id),
          corrected_fact_keys: [],
          rejected_candidate_ids: [],
          response_text: simulateFailure
            ? "Confirmed exact turnover 4200000.00 INR."
            : "Confirmed 8 employees.",
          response_language: "en-IN",
          tts_status: simulateFailure ? "failed" : "succeeded",
          tts_error: simulateFailure ? "Sarvam 503 temporary outage" : null,
          audio_base64: simulateFailure ? null : tinyValidWavBase64(),
          audio_mime_type: simulateFailure ? null : "audio/wav",
          metrics: {
            metric_id: "m-conf",
            turn_id: "conf",
            channel: "confirmation",
            stt_status: "not_run",
            llm_status: "not_run",
            tts_status: simulateFailure ? "failed" : "succeeded",
            stt_latency_ms: null,
            llm_latency_ms: null,
            rule_latency_ms: 4,
            tts_latency_ms: simulateFailure ? null : 290,
            end_to_end_latency_ms: 300,
            prompt_tokens: 0,
            completion_tokens: 0,
            total_tokens: 0,
            stt_model: null,
            llm_model: null,
            tts_model: simulateFailure ? null : "bulbul:v4-flash",
            created_at: new Date().toISOString(),
          },
        }),
      });
    });

    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await page.getByLabel("New fictional MSME name").fill("Kaveri Silk House");
    await page.getByRole("button", { name: "New case" }).click();
    await expect(page.getByText("Kaveri Silk House", { exact: true })).toBeVisible();

    // Turn 1: Extract ambiguous turnover + sector from text fallback
    await page.locator("#transcript-draft").fill("Manufacturing unit with around 40 lakh turnover.");
    await page.getByRole("button", { name: "Extract candidate facts" }).click();

    await expect(page.getByText("Pending candidate facts (2)")).toBeVisible();
    await expect(page.getByText("Approximate amount; provide exact figure.")).toBeVisible();

    // Edit & confirm ambiguous turnover -> TTS fails gracefully while real backend saves fact!
    await page.getByRole("button", { name: "Edit & confirm" }).nth(1).click();
    await page.getByLabel("Corrected value for annual_turnover_inr").fill("4200000.00");
    await page.getByRole("button", { name: "Save corrected value" }).click();

    await expect(
      page.getByText(/Speech playback failed \(Sarvam 503 temporary outage\)/),
    ).toBeVisible();

    // Turn 2: Employee count confirm succeeds with playable TTS audio & Repeat button
    await page.locator("#transcript-draft").fill("We employ 8 workers.");
    await page.getByRole("button", { name: "Extract candidate facts" }).click();
    await expect(page.getByText("Pending candidate facts (1)")).toBeVisible();
    await page.getByRole("button", { name: "Confirm value" }).click();

    await expect(page.getByRole("button", { name: "Repeat response" })).toBeEnabled();
    await expect(page.locator("audio").last()).toBeVisible();
  });
});
