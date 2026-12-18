import fs from "node:fs";
import { expect, test } from "@playwright/test";
import { makePlan, openProject, seedProject, selectFromList } from "./helpers";

test("evidence tab: route plan, steel check and history", async ({ page, request }) => {
  const { projectId } = await seedProject(request, "Evidence UI");
  const pdf = { name: "evidence.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(makePlan()) };
  await openProject(page, projectId);
  await page.getByRole("tab", { name: "Evidence" }).click();
  await expect(page.getByText("Not reconciled")).toBeVisible();
  await expect(page.getByRole("link", { name: "Download blank CSV" })).toBeVisible();

  // provisional route: 3 m then a 4 m drop = 7 m
  const routes = page.locator("section", { hasText: "Provisional routes" });
  await routes.locator('input[name="line_id"]').fill("GF-L1");
  await routes.locator('textarea[name="legs"]').fill("3,0\n0,-4");
  await routes.getByRole("button", { name: "Save route" }).click();
  await expect(routes.getByText(/Net 7(\.0+)? m/)).toBeVisible();

  // steel evidence: 12 bars of 16 mm over 3.5 m
  const add = page.locator("section", { hasText: "Add evidence" });
  await add.getByLabel("Type").selectOption("steel");
  await add.locator('input[name="subject"]').fill("C2 upper roof");
  await add.locator('textarea[name="inputs"]').fill("12,16,3.5");
  await add.locator('input[name="file"]').setInputFiles(pdf);
  await add.locator('input[name="reviewer"]').fill("A. Engineer");
  await add.locator('input[name="reference"]').fill("ST07 rev B p.8 C2");
  await add.locator('input[name="declaration"]').check();
  await add.getByRole("button", { name: "Submit evidence" }).click();
  const history = page.locator("section", { hasText: "Submission history" });
  await expect(history.getByText("steel:C2 upper roof")).toBeVisible();
  await expect(history.getByText(/66\.29\d* kg/)).toBeVisible();
  await expect(history.getByText("Current")).toBeVisible();
});

test("a shared floor can be divided and priced as one again", async ({ page, request }) => {
  const { projectId } = await seedProject(request, "Divider UI");
  await openProject(page, projectId);
  await selectFromList(page, "KITCHEN");
  await expect(page.getByText("Shared floor")).toHaveCount(0); // a single-label room has no divider section
  // a two-label open plan shows it: rename the kitchen into one
  await page.getByLabel("Room name").fill("KITCHEN / DINING");
  await page.getByLabel("Room name").press("Tab");
  await expect(page.getByText("Shared floor")).toBeVisible();
  await page.getByRole("button", { name: "Divide into two shares" }).click();
  await expect(page.getByText("Confirmed divider")).toBeVisible();
  await expect(page.locator("line[stroke='#e8590c']")).toHaveCount(1);
  await page.getByRole("button", { name: "Price as one floor" }).click();
  await expect(page.getByRole("button", { name: "Divide into two shares" })).toBeVisible();
});
