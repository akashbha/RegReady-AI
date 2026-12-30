import crypto from "crypto";
import { expect, test } from "@playwright/test";
import { E2E_DEV_JWT_SECRET } from "../playwright.config";

function b64Url(input: Buffer | string): string {
  const buf = typeof input === "string" ? Buffer.from(input, "utf8") : input;
  return buf.toString("base64").replace(/=/g, "").replace(/\+/g, "-").replace(/\//g, "_");
}

function signHs256Jwt(
  seed: string,
  role: "msme_applicant" | "reviewer" | "admin" = "msme_applicant",
): { token: string; userId: string } {
  const hex = crypto.createHash("sha256").update(seed).digest("hex");
  const userId = `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-8${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
  const now = Math.floor(Date.now() / 1000);
  const header = b64Url(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = b64Url(
    JSON.stringify({
      sub: userId,
      role: "authenticated",
      app_metadata: { role },
      aud: "authenticated",
      iss: "playwright-e2e",
      iat: now,
      exp: now + 3600,
    }),
  );
  const sig = b64Url(
    crypto.createHmac("sha256", E2E_DEV_JWT_SECRET).update(`${header}.${payload}`).digest(),
  );
  return { token: `${header}.${payload}.${sig}`, userId };
}

test.describe("Phase 6 AuthorityBridge & Reviewer Workspace E2E", () => {
  test("executes applicant escalation, admin assignment, clarification round-trip, and source-grounded resolution", async ({
    page,
    request,
  }, testInfo) => {
    const projTag = testInfo.project.name === "desktop-chromium" ? "DK" : "MB";
    const suffix = `${projTag}-${Date.now().toString(36)}`;
    const applicant = signHs256Jwt(`p6-app-${suffix}`, "msme_applicant");
    const reviewer = signHs256Jwt(`p6-rev-${suffix}`, "reviewer");
    const admin = signHs256Jwt(`p6-adm-${suffix}`, "admin");

    // 1. Ensure an active SourceVault synthetic citation exists for grounded resolution
    const draftRes = await request.post("http://127.0.0.1:8000/api/v1/sources/ingest", {
      headers: { Authorization: `Bearer ${admin.token}` },
      multipart: {
        source_code: `SYN-E2E-${suffix}`,
        title: `Synthetic E2E AuthorityBridge Guidance ${suffix}`,
        issuing_authority: "Synthetic Food Regulation Fixture",
        version_label: "v1.0-e2e",
        permitted_use: "synthetic_dev",
        journey_code: "SYNTHETIC-MSME-REG-2026",
        language: "en-IN",
        is_synthetic: "true",
        generate_embeddings: "false",
        raw_text: `Clause 5.1 (Ambiguous Annex Premises ${suffix}): Processing kitchens in adjacent annexes require documented operator clarification.`,
      },
    });
    expect(draftRes.status()).toBe(201);
    const createdSource = (await draftRes.json()) as {
      source: { source_id: string; source_code: string };
    };
    const sourceId = createdSource.source.source_id;

    const revSrc = await request.post(
      `http://127.0.0.1:8000/api/v1/sources/${sourceId}/review`,
      {
        headers: { Authorization: `Bearer ${admin.token}` },
        data: { approve: true, review_notes: "E2E source reviewed" },
      },
    );
    expect(revSrc.status()).toBe(200);
    const actSrc = await request.post(
      `http://127.0.0.1:8000/api/v1/sources/${sourceId}/activate`,
      {
        headers: { Authorization: `Bearer ${admin.token}` },
      },
    );
    expect(actSrc.status()).toBe(200);

    // 2. Applicant authenticates and instantiates SCN-08 (Ambiguous escalation)
    await page.goto("/escalation");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(applicant.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-08-HUMAN-INTERVENTION");
    await page.getByRole("button", { name: "Load fixture" }).click();
    await expect(page.getByTestId("active-escalation-card")).toBeVisible();
    await expect(page.getByTestId("applicant-escalation-status")).toHaveText("open");

    // 3. Verify Applicant CANNOT open Reviewer Workspace (HTTP 403 shown cleanly)
    await page.goto("/reviewer");
    await expect(page.getByTestId("reviewer-forbidden-panel")).toBeVisible();

    // 4. Switch to Admin token -> assign Reviewer in Reviewer Workspace UI
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(admin.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.getByTestId("reviewer-dossier-workspace")).toBeVisible();

    await page.getByPlaceholder("00000000-0000-0000-0000-000000000000").fill(reviewer.userId);
    await page.getByRole("button", { name: "Assign / Reassign Reviewer" }).click();
    await expect(page.getByTestId("reviewer-action-notice")).toContainText("assignment updated");

    // 5. Switch to Reviewer token -> inspect dossier -> request applicant clarification
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(reviewer.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.getByTestId("reviewer-dossier-workspace")).toBeVisible();

    await page
      .getByTestId("clarification-questions-input")
      .fill("Please confirm whether blending and packaging share the registered ground floor.");
    await page
      .getByTestId("clarification-notes-input")
      .fill("Clause 5.1 requires factual clarification from the applicant.");
    await page.getByTestId("request-clarification-btn").click();
    await expect(page.getByTestId("reviewer-action-notice")).toContainText(
      "returned to applicant",
    );

    // 6. Applicant selects active case, switches to Hindi, & submits clarification response
    await page.goto("/escalation");
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(applicant.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.locator("select[aria-label='Select existing case'] option")).toHaveCount(2);
    await page.getByLabel("Select existing case").selectOption({ index: 1 });
    await expect(page.getByTestId("applicant-escalation-status")).toHaveText("returned_to_user");

    // Switch language via header link (SPA navigation preserves active case) -> persists hi-IN on backend
    await page.getByRole("link", { name: /Language:/i }).click();
    await page.getByRole("radio", { name: /Hindi|हिन्दी/i }).first().click();
    await expect(page.getByRole("link", { name: /Language: Hindi/i })).toBeVisible();

    await page.goto("/escalation");
    await page.getByLabel("Select existing case").selectOption({ index: 1 });
    await expect(page.getByText(/सिम्युलेटेड विशेषज्ञ समीक्षा/i)).toBeVisible();
    await expect(page.getByTestId("applicant-escalation-status")).toHaveText("returned_to_user");
    await page
      .getByTestId("applicant-clarification-input")
      .fill("Yes, blending and packaging operate inside the single ground-floor annex.");
    await page.getByTestId("submit-clarification-response-btn").click();
    await expect(page.getByTestId("applicant-escalation-status")).toHaveText("in_review");

    // 7. Reviewer returns -> cites active SourceVault source -> resolves escalation
    await page.goto("/reviewer");
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(reviewer.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.getByTestId("reviewer-dossier-workspace")).toBeVisible();

    await page.getByRole("button", { name: new RegExp(createdSource.source.source_code) }).click();
    await page
      .getByTestId("resolution-notes-input")
      .fill("Clarified annex scope per cited synthetic SourceVault clause; guidance only.");
    await page.getByTestId("resolve-escalation-btn").click();
    await expect(page.getByTestId("reviewer-action-notice")).toContainText("resolved");

    // 8. Applicant confirms resolved summary & timeline on /escalation
    await page.goto("/escalation");
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(applicant.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.locator("select[aria-label='Select existing case'] option")).toHaveCount(2);
    await page.getByLabel("Select existing case").selectOption({ index: 1 });
    await expect(page.getByTestId("applicant-escalation-status")).toHaveText("resolved");
    await expect(page.getByTestId("applicant-resolution-summary")).toContainText(
      "Clarified annex scope",
    );
  });
});

test("staff startup loads only one queue and source list, with no applicant requests", async ({ page }) => {
  const { token } = signHs256Jwt("staff-startup", "admin");
  await page.addInitScript(t => sessionStorage.setItem("regready.bearer_token", t), token);
  const paths: string[] = [];
  page.on("request", req => {
    if (req.method() === "GET") paths.push(new URL(req.url()).pathname);
  });
  await page.route("**/api/v1/reviewer/queue*", route => route.fulfill({ json: {
    actor_role: "admin", total_count: 1,
    items: [{ case_id: "demo", escalation_id: "first", status: "open",
      case_code: "SYN-DEMO", business_name: "Demo", trigger_reason: "user_requested",
      summary: "Review requested", created_at: "2026-01-01T00:00:00Z" }],
  }}));
  await page.route("**/api/v1/reviewer/cases/demo", route => route.fulfill({ status: 503 }));
  const detail = page.waitForResponse(r => r.url().endsWith("/reviewer/cases/demo"));
  await page.goto("/reviewer");
  await detail;
  await expect(page.getByTestId("reviewer-queue-count")).toHaveText("1 escalation(s)");
  await page.getByRole("button", { name: "Refresh Queue" }).click();
  await expect(page.getByRole("button", { name: "Refresh Queue" })).toBeEnabled();
  expect(paths.filter(p => p === "/api/v1/reviewer/queue")).toHaveLength(2);
  expect(paths.filter(p => p === "/api/v1/sources")).toHaveLength(1);
  expect(paths.filter(p => p === "/api/v1/health")).toHaveLength(1);
  expect(paths.filter(p => /^\/api\/v1\/(cases|synthetic|ocr|evaluation)\b/.test(p))).toEqual([]);
});

test("staff dashboard redirects to the queue and failed requests do not show zero cases", async ({ page }) => {
  const { token } = signHs256Jwt("staff-error", "reviewer");
  await page.addInitScript(t => sessionStorage.setItem("regready.bearer_token", t), token);
  await page.route("**/api/v1/reviewer/queue*", route => route.fulfill({ status: 503 }));
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/reviewer$/);
  await expect(page.getByText(/Queue unavailable/)).toBeVisible();
  await expect(page.getByTestId("reviewer-queue-empty")).toHaveCount(0);
  await expect(page.getByTestId("reviewer-queue-count")).toHaveCount(0);
});
