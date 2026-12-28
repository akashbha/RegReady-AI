import { expect, test } from "@playwright/test";

test.describe("Phase 7.2 Human Voice Research Portal", () => {
  test("renders welcome screen on /research/voice without horizontal overflow", async ({ page }) => {
    await page.goto("/research/voice");
    await expect(
      page.getByText("RegReady AI — Voice Research Programme"),
    ).toBeVisible();
    await expect(
      page.getByText("Welcome to the Multilingual Voice Study"),
    ).toBeVisible();
    await expect(page.getByLabel("Private Invitation Code")).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    expect(overflow).toBe(false);
  });

  test("renders admin dashboard shell on /admin/voice-research", async ({ page }) => {
    await page.goto("/admin/voice-research");
    await expect(page.getByText("Voice Research Administration")).toBeVisible();
    await expect(
      page.getByText("Generate Private Volunteer Invitation"),
    ).toBeVisible();
  });
});
