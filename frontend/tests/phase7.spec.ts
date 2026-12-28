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

test.describe("Phase 7 Evaluation Dashboard & RBAC E2E", () => {
  test("blocks MSME applicants with 403 notice and renders admin-executed genuine benchmarks", async ({
    page,
  }, testInfo) => {
    const projTag = testInfo.project.name === "desktop-chromium" ? "DK" : "MB";
    const suffix = `${projTag}-${Date.now().toString(36)}`;
    const applicant = signHs256Jwt(`p7-app-${suffix}`, "msme_applicant");
    const admin = signHs256Jwt(`p7-adm-${suffix}`, "admin");

    // 1. MSME applicant signs in and sees explicit authorization notice (no leaked metrics)
    await page.goto("/evaluation");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(applicant.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await expect(
      page.getByText("Reviewer or Administrator authorization required"),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Run offline Phase 7 harness" })).toHaveCount(0);

    // 2. Admin signs in, executes offline Phase 7 suite, inspects charts & downloads sanitized CSV
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(admin.token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    const execBtn = page.getByRole("button", { name: "Run offline Phase 7 harness" });
    await expect(execBtn).toBeVisible();
    await execBtn.click();

    await expect(page.getByText("Speech & Extraction Cohorts (Separated)")).toBeVisible({
      timeout: 30000,
    });
    await expect(page.getByText("Hybrid RAG vs Baselines (60 Queries)")).toBeVisible();
    await expect(
      page.getByText("Deterministic Pipeline vs Baselines (55 Scenarios)"),
    ).toBeVisible();
    await expect(
      page.getByText("Offline Heuristic Baseline (Handwritten, Non-LLM)"),
    ).toBeVisible();
    await expect(page.getByText("AuthorityBridge & Adversarial (40/40)")).toBeVisible();
    await expect(page.getByText("E2E Simulated Journeys (20/20)")).toBeVisible();
    await expect(page.getByText("Failed, Provider-Error & Pending Cases")).toBeVisible();

    const csvPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download CSV" }).click();
    const csvDownload = await csvPromise;
    expect(csvDownload.suggestedFilename()).toContain(".csv");
  });
});
