import { expect, test } from "@playwright/test";

test.describe("Phase 7.2 Human Voice Research Portal", () => {
  test("renders welcome screen on /research/voice without horizontal overflow", async ({ page }) => {
    await page.goto("/research/voice");
    await expect(page.getByText("RegReady AI — Voice Research Programme")).toBeVisible();
    await expect(page.getByText("Welcome to the Multilingual Voice Study")).toBeVisible();
    await expect(page.getByLabel("Private Invitation Code")).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    expect(overflow).toBe(false);
  });

  test("renders admin dashboard shell on /admin/voice-research", async ({ page }) => {
    await page.goto("/admin/voice-research");
    await expect(page.getByText("Voice Research Administration")).toBeVisible();
    await expect(page.getByText("Generate Private Volunteer Invitation")).toBeVisible();
  });

  test("rejects invalid invitation token cleanly", async ({ page }) => {
    await page.route("**/api/v1/voice-research/session", async (route) => {
      await route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({ error: { message: "Invalid invitation token." } }),
      });
    });
    await page.goto("/research/voice");
    await page.getByLabel("Private Invitation Code").fill("invalid-token-123456");
    await page.getByRole("button", { name: "Get Started" }).click();
    await expect(page.getByText("Invalid invitation token.")).toBeVisible();
  });

  test("walks consent refusal, consent acceptance, and mic permission denial", async ({ page }) => {
    await page.route("**/api/v1/voice-research/session", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          speaker_label: "SPK-01",
          language_codes: ["en-IN"],
          consent_completed: false,
          participant_status: "active",
          total_assigned: 1,
          submitted_count: 0,
          estimated_minutes: 1,
          assignments: [
            {
              assignment_id: "a-1",
              utterance_id: "VB-EN-01",
              language_code: "en-IN",
              script_variant: "en-IN",
              reference_transcript: "Our annual turnover is forty two lakh rupees.",
              acoustic_condition: "quiet",
              noisy: false,
              status: "pending",
            },
          ],
        }),
      });
    });
    await page.route("**/api/v1/voice-research/consent", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ consent_completed: true }),
      });
    });
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "mediaDevices", {
        value: {
          getUserMedia: () => Promise.reject(new DOMException("Denied", "NotAllowedError")),
        },
        configurable: true,
      });
    });

    await page.goto("/research/voice");
    await page.getByLabel("Private Invitation Code").fill("valid-mock-token-123456");
    await page.getByRole("button", { name: "Get Started" }).click();
    await expect(page.getByText("Informed Consent (SPK-01)")).toBeVisible();

    // Refuse incomplete consent
    await page.getByRole("button", { name: "Accept & Continue" }).click();
    await expect(
      page.getByText("All six independent confirmations are required before continuing."),
    ).toBeVisible();

    // Accept all 6 independent boxes
    for (const box of await page.locator('input[type="checkbox"]').all()) {
      await box.check();
    }
    await page.getByRole("button", { name: "Accept & Continue" }).click();
    await expect(page.getByText("Microphone Setup")).toBeVisible();

    // Permission denied handled honestly
    await page.getByRole("button", { name: "Test Microphone" }).click();
    await expect(
      page.getByText("Microphone permission denied. Please allow access and retry."),
    ).toBeVisible();
  });

  test("handles failed withdrawal honestly without claiming deletion", async ({ page }) => {
    await page.route("**/api/v1/voice-research/session", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          speaker_label: "SPK-01",
          language_codes: ["en-IN"],
          consent_completed: true,
          participant_status: "completed",
          total_assigned: 1,
          submitted_count: 1,
          estimated_minutes: 1,
          assignments: [],
        }),
      });
    });
    await page.route("**/api/v1/voice-research/withdraw", async (route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ error: { message: "Storage deletion failed." } }),
      });
    });

    await page.goto("/research/voice");
    await page.getByLabel("Private Invitation Code").fill("valid-mock-token-123456");
    await page.getByRole("button", { name: "Get Started" }).click();
    await expect(page.getByText("Thank You for Participating")).toBeVisible();
    await page.getByRole("button", { name: "Withdraw & Delete My Recordings" }).click();
    await expect(page.getByText("Storage deletion failed.")).toBeVisible();
  });
});
