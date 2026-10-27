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
  // The demo audit runs FCAS (R-TXN-05). On this statement the rows it ranks are already reported by
  // R-TXN-01, so the check reports the overlap instead of repeating them.
  await expect(page.getByRole("row", { name: /Unusual for this party \(FCAS\) R-TXN-05 .*already reported by R-TXN-01/ })).toBeVisible();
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

const INVOICES = "sample_files/demo_invoices";

async function uploadInvoice(page: Page, file: string) {
  await page.locator('input[type="file"]').setInputFiles(`${INVOICES}/${file}`);
  await expect(page.getByRole("dialog")).toBeVisible();
}

async function closeDrawer(page: Page) {
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
}

test("E2E-04: invoice upload → review → correction → re-validation → duplicate; auditor is read-only", async ({ page, browser }) => {
  await register(page, `${unique("owner")}@example.test`, { org: unique("org") });
  await page.goto("/audits");
  await page.getByTestId("load-demo").first().click();
  await expect(page.getByRole("button", { name: "Generate report" })).toBeVisible({ timeout: 90_000 });
  const auditUrl = page.url().split("?")[0];
  await page.getByRole("tab", { name: "Invoices" }).click();

  // A consistent digital invoice: read from the text layer (no OCR), all checks pass.
  await uploadInvoice(page, "bright_supplies_BS-0451.pdf");
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Read from the PDF text layer (no OCR)")).toBeVisible();
  await expect(drawer.getByText("All checks pass")).toBeVisible();
  await expect(drawer.getByLabel("Invoice number")).toHaveValue("BS-0451");
  await closeDrawer(page);

  // A printed arithmetic error is flagged; correcting it and re-validating clears it, and the original is kept.
  await uploadInvoice(page, "k_rao_KR-0907.pdf");
  await expect(drawer.getByText("V-TOTAL")).toBeVisible();
  await drawer.getByLabel("Total", { exact: true }).fill("75000");
  await drawer.getByRole("button", { name: "Save and mark reviewed" }).click();
  await expect(drawer.getByText("All checks pass")).toBeVisible();
  await expect(drawer.getByText("Originally read: 57000")).toBeVisible();
  await expect(drawer.getByText("Reviewed", { exact: true })).toBeVisible();
  await closeDrawer(page);

  // The same invoice re-typed with a different number format is reported as a likely duplicate.
  await uploadInvoice(page, "bright_supplies_BS-451_copy.pdf");
  await expect(drawer.getByText("Possible duplicate")).toBeVisible();
  await expect(drawer.getByText(/same supplier GSTIN/)).toBeVisible();
  await closeDrawer(page);

  // Corrections persisted: reload and reopen.
  await page.reload();
  await page.getByRole("button", { name: /Review invoice KR-0907/ }).click();
  await expect(page.getByRole("dialog").getByText("Originally read: 57000")).toBeVisible();
  await closeDrawer(page);

  // A CA auditor in the same organisation can review but cannot upload or correct invoices.
  await page.goto("/settings?tab=organisation");
  await page.getByLabel("Role").selectOption("CA_AUDITOR");
  await page.getByRole("button", { name: "Create invitation" }).click();
  const code = (await page.locator(".select-all").textContent())?.trim() ?? "";
  const auditor = await (await browser.newContext()).newPage();
  await register(auditor, `${unique("auditor")}@example.test`, { invite: code });
  await auditor.goto(`${auditUrl}?tab=reconciliation`);
  await expect(auditor.getByRole("button", { name: /Review invoice KR-0907/ })).toBeVisible();
  await expect(auditor.getByRole("button", { name: "Upload invoice" })).toHaveCount(0);
  await auditor.getByRole("button", { name: /Review invoice KR-0907/ }).click();
  await expect(auditor.getByRole("dialog").getByText("Originally read: 57000")).toBeVisible();
  await expect(auditor.getByRole("button", { name: /Mark reviewed/ })).toHaveCount(0);
});
