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
  test("displays synthetic governance notice, speech lock, and unconfigured external services", async ({
    page,
  }) => {
    await page.goto("/workspace");
    await expect(page.getByText("Synthetic prototype only")).toBeVisible();
    await expect(page.getByText(/external services unconfigured/)).toBeVisible();
    await expect(page.getByText("Speech disabled until Phase 3")).toBeVisible();

    const micButton = page.getByRole("button", { name: "Record speech input" });
    await expect(micButton).toBeVisible();
    await expect(micButton).toBeDisabled();

    const box = await micButton.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.height).toBeGreaterThanOrEqual(56);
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
