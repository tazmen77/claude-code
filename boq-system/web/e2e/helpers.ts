import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, type APIRequestContext, type Page } from "@playwright/test";

const API_DIR = path.join(__dirname, "..", "..", "api");
const OUT = path.join(__dirname, ".data", "plans");

/** A synthetic 1:100 vector plan (BEDROOM, BATH, KITCHEN with an L counter, CORRIDOR) made by the API's
 * own test fixture, so no binary drawings live in the repo. */
export function makePlan(name = "plan.pdf"): string {
  fs.mkdirSync(OUT, { recursive: true });
  const file = path.join(OUT, name);
  if (!fs.existsSync(file)) {
    execFileSync("python3", ["-c",
      "import sys; from pathlib import Path; from tests.fixtures import make_plan; " +
      "make_plan(Path(sys.argv[1]), finishes=True, counters=True)", file], { cwd: API_DIR });
  }
  return file;
}

export interface Room {
  id: string;
  name: string;
  counter_auto_m: number | null;
}

/** Project with the sample plan uploaded, rooms detected and a ceiling height set. */
export async function seedProject(request: APIRequestContext, name: string) {
  const p = await (await request.post("/api/projects", { data: { name } })).json();
  const pdf = makePlan();
  const up = await request.post(`/api/projects/${p.id}/drawings`, {
    multipart: { files: { name: "plan.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(pdf) } },
  });
  expect(up.ok()).toBeTruthy();
  const page = (await up.json())[0].pages[0];
  await request.patch(`/api/projects/${p.id}`, { data: { settings: { ceiling_height_m: 3.0 } } });
  const det = await (await request.post(`/api/pages/${page.id}/detect`, { data: {} })).json();
  const rooms: Record<string, Room> = Object.fromEntries(det.page.rooms.map((r: Room) => [r.name, r]));
  return { projectId: p.id as string, pageId: page.id as string, rooms };
}

export async function openProject(page: Page, projectId: string) {
  await page.goto(`/projects/${projectId}`);
  await expect(page.getByRole("button", { name: "Detect rooms" })).toBeVisible();
  await expect(page.locator("polygon[data-room]").first()).toBeAttached();
}

export async function selectFromList(page: Page, name: string) {
  await page.getByRole("button", { name: new RegExp(`^${name}`) }).click();
  await expect(page.getByLabel("Counter length (m)")).toBeVisible();
}
