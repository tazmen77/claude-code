import fs from "node:fs";
import { expect, test } from "@playwright/test";
import { makePlan } from "./helpers";

test("one unreadable file in a batch is reported; the readable one is kept", async ({ page, request }) => {
  const p = await (await request.post("/api/projects", { data: { name: "Upload batch" } })).json();
  await page.goto(`/projects/${p.id}`);
  await page.locator('input[type="file"]').setInputFiles([
    { name: "good.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(makePlan()) },
    { name: "bad.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a pdf") },
  ]);
  await expect(page.getByText(/Could not read bad\.pdf/)).toBeVisible();
  await expect(page.getByText("good.pdf")).toBeVisible();
  const proj = await (await request.get(`/api/projects/${p.id}`)).json();
  expect(proj.drawings.map((d: { filename: string }) => d.filename)).toEqual(["good.pdf"]);
});
