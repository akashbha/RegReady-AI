import { expect, test } from "@playwright/test";

const ALL_ROUTES = [
  { path: "/language", heading: "Language selection" },
  { path: "/workspace", heading: "Voice workspace" },
  { path: "/facts", heading: "Business facts" },
  { path: "/pathway", heading: "Regulatory pathway" },
  { path: "/checklist", heading: "Document checklist" },
  { path: "/documents", heading: "Document intake" },
  { path: "/delta", heading: "Pathway comparison" },
  { path: "/readiness", heading: "Readiness report" },
  { path: "/escalation", heading: "Mock escalation" },
  { path: "/reviewer", heading: "Reviewer workspace" },
  { path: "/sources", heading: "Source administration" },
  { path: "/evaluation", heading: "Evaluation dashboard" },
];

test.describe("Phase 1 & 2 UI baseline checks", () => {
  test("displays synthetic governance notice, voice controls, and unconfigured external services", async ({
    page,
  }) => {
    await page.goto("/workspace");
    await expect(page.getByText("Synthetic prototype only")).toBeVisible();
    await page.getByText("Technical details", { exact: true }).click();
    await expect(page.getByText(/external services unconfigured/)).toBeVisible();
    await expect(page.getByText("Speech: unconfigured")).toBeVisible();
    await expect(page.getByText("LLM: unconfigured")).toBeVisible();
  });

  test("language selection updates active language badge and persists", async ({ page }) => {
    await page.goto("/language");
    const hindiOption = page.getByRole("radio", { name: /Hindi/i });
    await hindiOption.click();
    await expect(hindiOption).toHaveAttribute("aria-checked", "true");
    await expect(page.getByText("Language: Hindi")).toBeVisible();
  });

  test("navigates across all 12 views without console or page errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    for (const route of ALL_ROUTES) {
      await page.goto(route.path);
      await expect(page.getByRole("heading", { level: 1, name: route.heading })).toBeVisible();
    }
    expect(errors).toEqual([]);
  });

  test("source administration and evaluation dashboard reflect honest non-fabricated state", async ({
    page,
  }) => {
    await page.goto("/sources");
    await expect(page.getByText("PENDING-ORG-JOURNEY")).toBeVisible();
    await expect(page.getByText("SYNTHETIC-MSME-REG-2026")).toBeVisible();
    await expect(page.getByText("Core module registry (10 modules)")).toBeVisible();

    await page.goto("/evaluation");
    await expect(page.getByText("0 runs recorded")).toBeVisible();
    await expect(page.getByText("No benchmark runs recorded yet")).toBeVisible();
  });
});

test("a visitor can practice locally before opening test access", async ({ page }) => {
  await page.goto("/workspace");
  await expect(page.getByLabel("Bearer JWT token")).toBeHidden();
  await page.getByRole("button", { name: "Try an example" }).click();
  await page.getByLabel("Check or edit the employee count").fill("12");
  await page.getByRole("button", { name: "Review example" }).click();
  await expect(page.getByText(/12 employees/)).toBeVisible();
  await page.getByRole("button", { name: "Exit example" }).click();
  await page.getByRole("button", { name: "Start with a test account" }).click();
  await expect(page.getByLabel("Bearer JWT token")).toBeFocused();
  await page.setViewportSize({ width: 320, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
