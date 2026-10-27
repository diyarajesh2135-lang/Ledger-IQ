import { expect, test, type Page } from "@playwright/test";

const PASSWORD = "E2E-password-" + Math.random().toString(36).slice(2, 10);
const unique = (prefix: string) => `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;

async function closeTourIfShown(page: Page) {
  const skip = page.getByRole("button", { name: /^(Skip|Close)$/ });
  if (await skip.isVisible().catch(() => false)) await skip.click();
}

async function register(page: Page, email: string, how: { org: string } | { invite: string }) {
  await page.goto("invite" in how ? `/register?invite=${encodeURIComponent(how.invite)}` : "/register");
  await page.getByLabel("Email").fill(email);
  if ("org" in how) await page.getByLabel("New organisation ID").fill(how.org);
  else await expect(page.getByLabel("Invitation code")).toHaveValue(how.invite);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await closeTourIfShown(page);
}

test("E2E-01: new organisation → demo audit → findings → report", async ({ page }) => {
  await register(page, `${unique("owner")}@example.test`, { org: unique("org") });
  await page.goto("/audits");
  await page.getByTestId("load-demo").first().click();
  await expect(page).toHaveURL(/\/audits\/[^/]+$/);
  // The run is queued then completed by the backend worker; the workspace polls until done.
  await expect(page.getByRole("button", { name: "Generate report" })).toBeVisible({ timeout: 90_000 });
  await page.getByRole("tab", { name: /Findings/ }).click();
  await expect(page.getByRole("cell", { name: "High", exact: true }).first()).toBeVisible();
  // Record a review decision on the first finding; it is kept in the audit trail.
  await page.getByRole("row").filter({ hasText: "TXN-12" }).first().click();
  await page.getByRole("button", { name: "Mark reviewed" }).click();
  await page.getByRole("button", { name: "Save — Mark reviewed" }).click();
  await expect(page.getByText("TXN-12: Reviewed")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Generate report" }).click();
  await expect(page).toHaveURL(/\/reports\/[^/]+$/);
  await expect(page.getByText(/Demo/).first()).toBeVisible();
});

test("E2E-02: admin invites a CA auditor, who joins with the code and cannot import", async ({ page, browser }) => {
  await register(page, `${unique("admin")}@example.test`, { org: unique("org") });
  await page.goto("/settings?tab=organisation");
  await page.getByLabel("Role").selectOption("CA_AUDITOR");
  await page.getByRole("button", { name: "Create invitation" }).click();
  const code = (await page.locator(".select-all").textContent())?.trim() ?? "";
  expect(code.length).toBeGreaterThan(20);

  const auditor = await (await browser.newContext()).newPage();
  await register(auditor, `${unique("auditor")}@example.test`, { invite: code });
  await auditor.goto("/settings?tab=account");
  await expect(auditor.getByText("Ca auditor", { exact: true })).toBeVisible();
  // The server refuses imports for this role even though the button is visible.
  await auditor.goto("/audits");
  await auditor.getByTestId("load-demo").first().click();
  await expect(auditor.getByText("Your role cannot import the demo data.")).toBeVisible();

  // The same code cannot be used twice.
  const third = await (await browser.newContext()).newPage();
  await third.goto(`/register?invite=${encodeURIComponent(code)}`);
  await third.getByLabel("Email").fill(`${unique("late")}@example.test`);
  await third.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await third.getByLabel("Confirm password").fill(PASSWORD);
  await third.getByRole("button", { name: "Create account" }).click();
  await expect(third.getByText(/invalid, expired or already used/)).toBeVisible();
});

test("E2E-03: an existing organisation cannot be joined by registering with its ID", async ({ page, browser }) => {
  const org = unique("org");
  await register(page, `${unique("first")}@example.test`, { org });
  const other = await (await browser.newContext()).newPage();
  await other.goto("/register");
  await other.getByLabel("Email").fill(`${unique("intruder")}@example.test`);
  await other.getByLabel("New organisation ID").fill(org);
  await other.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await other.getByLabel("Confirm password").fill(PASSWORD);
  await other.getByRole("button", { name: "Create account" }).click();
  await expect(other.getByText(/already exists/)).toBeVisible();
});
