import crypto from "crypto";
import fs from "fs";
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

test.describe("Phase 5 LangGraph Orchestration, Downloadable PDF & EvidenceGraph E2E", () => {
  test("visualizes EvidenceGraph provenance, filters PathDelta, and generates/downloads watermarked PDFs", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`p5-e2e-${testInfo.project.name}`);

    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.getByLabel("Synthetic scenario fixture")).toBeVisible();

    // 1. Load SCN-01 (Complete Mock Application Draft)
    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-01-NORMAL-PATHWAY");
    await page.getByRole("button", { name: "Load fixture" }).click();
    await expect(page.getByText("PATHWAY_MICRO_EXEMPT_FILING").first()).toBeVisible();

    // 2. Inspect Interactive EvidenceGraph & Accessible List View on /pathway
    await page.goto("/pathway");
    await expect(page.getByTestId("evidence-graph-card")).toBeVisible();
    const firstNode = page.locator("[data-testid^='eg-node-']").first();
    await expect(firstNode).toBeVisible();
    await firstNode.click();
    await expect(page.getByTestId("eg-provenance-panel")).toContainText("Connected edges");

    await page.getByTestId("eg-mode-list").click();
    await expect(page.getByTestId("evidence-graph-list")).toBeVisible();
    await page.getByTestId("eg-mode-graph").click();

    // 3. Generate & download real binary watermarked PDF on /readiness
    await page.goto("/readiness");
    await expect(page.getByText("Complete Mock Preparation Package")).toBeVisible();
    await page.getByTestId("generate-pdf-btn").click();
    await expect(page.getByTestId("download-pdf-btn")).toBeVisible();
    await expect(page.getByText(/SHA-256/)).toBeVisible();

    const downloadPromise = page.waitForEvent("download");
    await page.getByTestId("download-pdf-btn").click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toContain(".pdf");
    const dlPath = await download.path();
    expect(dlPath).toBeTruthy();
    if (dlPath) {
      const head = fs.readFileSync(dlPath).subarray(0, 5).toString("ascii");
      expect(head).toBe("%PDF-");
    }

    // 4. Reload browser and verify persisted case & PDF artifact survive cleanly
    await page.reload();
    await expect(page.getByTestId("download-pdf-btn")).toBeVisible();

    // 5. Load SCN-02 (Fact Change Delta) -> check invalidated historical pack + PathDelta highlight
    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-02-FACT-CHANGE-DELTA");
    await page.getByRole("button", { name: "Load fixture" }).click();
    await expect(page.getByText("PATHWAY_STANDARD_REGISTRATION").first()).toBeVisible();
    await expect(page.getByTestId("pack-history-1")).toContainText("INVALIDATED / HISTORICAL ARTIFACT");

    await page.goto("/pathway");
    await expect(page.getByTestId("eg-delta-filter")).toBeVisible();
    await page.getByTestId("eg-delta-filter").click();
    await expect(page.getByTestId("eg-delta-filter")).toContainText("Showing PathDelta affected");

    // 6. Load SCN-08 (Human Escalation) -> wait for load, then generate escalation summary PDF
    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-08-HUMAN-INTERVENTION");
    await page.getByRole("button", { name: "Load fixture" }).click();
    await expect(page.getByText("Synthetic Vindhya Artisanal Digital Fixture").first()).toBeVisible();
    await page.goto("/escalation");
    await page.getByRole("button", { name: /Generate Escalation Summary PDF/i }).click();
    const reviewDownload = page.waitForEvent("download");
    await page.getByRole("link", { name: /Download Escalation PDF/i }).click();
    const review = await reviewDownload;
    expect(review.suggestedFilename()).toMatch(/^RegReady-Review-.*-r[0-9]+[.]pdf$/);
    expect(fs.readFileSync(await review.path()).subarray(0, 5).toString("ascii")).toBe("%PDF-");
  });

  test("handles unconfigured LLM recoverable state in LangGraph turn cleanly without data loss", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`p5-rec-${testInfo.project.name}`);

    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await page.getByLabel("New fictional MSME name").fill("Coorg Honey Traders");
    await page.getByRole("button", { name: "New case" }).click();
    await expect(page.getByText("Coorg Honey Traders", { exact: true })).toBeVisible();

    await page.locator("#transcript-draft").fill("Our turnover is 30 lakh.");
    await page.getByRole("button", { name: "Extract candidate facts" }).click();
    await expect(page.getByTestId("workflow-recoverable-alert")).toBeVisible();
    await expect(page.getByTestId("lg-checkpoint-badge")).toContainText("failed_recoverable");
  });
});

test("reopening revision 10 keeps the transcript without replaying revision 2", async ({ page }) => {
  const token = signHs256Jwt("checkpoint-history-owner");
  const created = await page.request.post("http://127.0.0.1:8000/api/v1/cases", {
    headers: { Authorization: `Bearer ${token}` },
    data: { business_name: "Sahyadri Foods", preferred_language: "en-IN" },
  });
  expect(created.ok()).toBeTruthy();
  const assessment = await created.json();
  const id = assessment.case_id;
  await page.addInitScript(({ id, token }) => {
    sessionStorage.setItem("regready.bearer_token", token);
    sessionStorage.setItem("regready.active_case_id", id);
  }, { id, token });
  let withPending = false;
  let rulesChanged = false;
  const writes: string[] = [];
  page.on("request", request => {
    if (request.url().includes("/cases/") && request.method() === "POST") writes.push(request.url());
  });
  await page.route(`**/api/v1/cases/${id}`, route => route.fulfill({ json: {
    ...assessment, case_revision: 10,
    conversation_turns: [{ channel: "text", raw_transcription: "We make packaged snacks." }],
    pending_candidates: withPending ? ["first", "second"].map(candidate_id => ({
      candidate_id, source_case_revision: 2, confirmation_state: "unconfirmed", normalized_value: 18,
    })) : [],
  }}));
  await page.route(`**/api/v1/cases/${id}/workflow/state`, route => route.fulfill({ json: {
    case_id: id, case_revision: 10, has_checkpoint: true, ruleset_version: rulesChanged ? "v2" : "v1",
    checkpoint: { case_id: id, case_revision: rulesChanged ? 10 : 2, ruleset_version: "v1", stale: !withPending,
      workflow_status: withPending ? "awaiting_confirmation" : "stale_checkpoint" },
  }}));
  await page.goto("/workspace");
  await expect(page.getByTestId("lg-checkpoint-badge")).toHaveText("Assessment updated");
  await expect(page.getByText("We make packaged snacks.")).toBeVisible();
  await expect(page.getByTestId("assessment-update")).toContainText("only what changed");
  await expect(page.getByText("Repeat response")).toHaveCount(0);
  withPending = true;
  await page.reload();
  await expect(page.getByTestId("assessment-update")).toContainText("can no longer be confirmed");
  await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Type an update" }).click();
  await expect(page.locator("#transcript-draft")).toBeFocused();
  withPending = false;
  rulesChanged = true;
  await page.reload();
  await expect(page.getByRole("link", { name: "Review requirements" })).toHaveAttribute("href", "/pathway");
  expect(writes).toEqual([]);
});
