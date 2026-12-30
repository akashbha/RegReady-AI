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

test.describe("Phase 2 Deterministic Engine E2E", () => {
  test("surfaces invalid JWT auth error cleanly without bypassing auth", async ({ page }) => {
    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill("invalid.token.value");
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.getByText(/Request failed/i)).toBeVisible();
  });

  test("executes full deterministic journey: scenario load, fact edit, PathDelta, ledger, evidence, and readiness", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`e2e-applicant-1-${testInfo.project.name}`);
    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await expect(page.getByLabel("Synthetic scenario fixture")).toBeVisible();

    // Load SCN-02 scenario fixture
    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-02-FACT-CHANGE-DELTA");
    await page.getByRole("button", { name: "Load fixture" }).click();

    await expect(page.getByText("PATHWAY_STANDARD_REGISTRATION").first()).toBeVisible();
    await expect(page.getByText(/prior pack\(s\) invalidated/i)).toBeVisible();

    // Inspect PathDelta comparison
    await page.goto("/delta");
    await expect(page.getByText(/PATHWAY_MICRO_EXEMPT_FILING → PATHWAY_STANDARD_REGISTRATION/)).toBeVisible();

    // Inspect Dual-axis Ledger & EvidenceGraph on Pathway page
    await page.goto("/pathway");
    await expect(page.getByText("REQ-SYN-STANDARD-FILING")).toBeVisible();
    await expect(page.getByText("REQ-SYN-LEASE-INSPECTION")).toBeVisible();
    await expect(page.getByText("EvidenceGraph provenance snapshot")).toBeVisible();

    // Correct annual turnover back to 4200000.00 in Business Facts -> flips back to Micro
    await page.goto("/facts");
    await page.getByLabel("Fact key").selectOption("annual_turnover_inr");
    await page.getByLabel("Normalized value").fill("4200000.00");
    await page.getByLabel("Correction or confirmation note (optional)").fill("E2E verification edit");
    await page.getByRole("button", { name: "Confirm fact and recompute pathway" }).click();
    await expect(page.getByText("PATHWAY_MICRO_EXEMPT_FILING").first()).toBeVisible();

    // Inspect Readiness Pack -> Ready for mock preparation (since SCN-02 includes synthetic_identity_declaration)
    await page.goto("/readiness");
    await expect(page.getByText("ready_for_mock_preparation").first()).toBeVisible();
    await expect(page.getByText("SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION").first()).toBeVisible();
  });

  test("demonstrates ambiguous clause AuthorityBridge escalation in SCN-05", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`e2e-applicant-2-${testInfo.project.name}`);
    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();

    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-05-AMBIGUOUS-CONDITION");
    await page.getByRole("button", { name: "Load fixture" }).click();

    await expect(page.getByText("Human clarification required (AuthorityBridge)")).toBeVisible();
    await page.goto("/escalation");
    await expect(page.getByText("ambiguous_requirement")).toBeVisible();
    await expect(page.getByText("REQ-SYN-HYBRID-INTERPRETATION")).toBeVisible();
  });
});
