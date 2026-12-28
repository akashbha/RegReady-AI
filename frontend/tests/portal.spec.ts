import { expect, test } from "@playwright/test";

test("visitor changes language and reviews the sample checklist without a case", async ({ page }) => {
  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") writes.push(request.url());
  });
  await page.goto("/");
  await page.getByRole("button", { name: "ಕನ್ನಡ" }).click();
  await expect(page.locator("blockquote")).toHaveAttribute("lang", "kn-IN");
  await page.getByRole("link", { name: "Try the bakery demo" }).click();
  await page.getByLabel("Employees").fill("12");
  await page.getByRole("button", { name: "See sample checklist" }).click();
  await page.getByLabel("Employee list").check();
  await page.getByRole("button", { name: "Review progress" }).click();
  await expect(page.getByText("1 of 3 sample documents selected")).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByLabel("Employees").fill("8");
  await page.getByRole("button", { name: "See sample checklist" }).click();
  await expect(page.getByLabel("Employee list")).toHaveCount(0);
  expect(writes).toEqual([]);
});

test("dashboard requires an account and disabled auth cannot send credentials", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeDisabled();
  await page.getByRole("link", { name: "Create an account" }).click();
  await expect(page.getByRole("button", { name: "Create account" })).toBeDisabled();
  await page.setViewportSize({ width: 320, height: 720 });
  for (const path of ["/", "/signup", "/demo"]) {
    await page.goto(path);
    await expect(page.locator("h1")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});
