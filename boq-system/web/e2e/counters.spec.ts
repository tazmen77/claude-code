import { expect, test } from "@playwright/test";
import { openProject, seedProject, selectFromList } from "./helpers";

const NONE = "No counter lines found on the drawing";

test("kitchen counter is measured from the drawing, drawn on the plan, and can be overridden", async ({
  page,
  request,
}) => {
  const { projectId, rooms } = await seedProject(request, "Counters");
  expect(rooms.KITCHEN.counter_auto_m).toBeCloseTo(5.2, 0);
  await openProject(page, projectId);
  await selectFromList(page, "KITCHEN");

  await expect(page.getByText(/Measured from the drawing: 5\.\d+ m along 2 runs/)).toBeVisible();
  // the two runs of the L counter are drawn (white halo + blue line each)
  await expect(page.locator('svg line[stroke="var(--brand)"]')).toHaveCount(2);

  const input = page.getByLabel("Counter length (m)");
  await input.fill("3");
  await input.press("Enter");
  await expect(page.getByText(/Your length is used; the drawing measures 5\.\d+ m/)).toBeVisible();

  await page.getByRole("button", { name: "Use measured" }).click();
  await expect(page.getByText(/Measured from the drawing/)).toBeVisible();
  await expect(input).toHaveValue("");
});

test("'no counter lines' hint belongs to the room that was measured", async ({ page, request }) => {
  const { projectId, rooms } = await seedProject(request, "Hint per room");
  // two rooms without counter lines, turned into kitchens so the counter field shows
  for (const n of ["BEDROOM", "CORRIDOR"]) {
    await request.patch(`/api/rooms/${rooms[n].id}`, { data: { category: "kitchen" } });
  }
  await openProject(page, projectId);
  await selectFromList(page, "BEDROOM");
  await expect(page.getByText(NONE)).toHaveCount(0);
  await page.getByRole("button", { name: "Measure from drawing" }).click();
  await expect(page.getByText(NONE)).toBeVisible();

  // pick the other room on the plan while the detail panel is open
  await page.locator(`polygon[data-room="${rooms.CORRIDOR.id}"]`).click({ force: true });
  await expect(page.getByLabel("Room name")).toHaveValue("CORRIDOR");
  await expect(page.getByText(NONE)).toHaveCount(0);
});

test("a failed measure request does not claim no lines were found", async ({ page, request }) => {
  const { projectId, rooms } = await seedProject(request, "Measure fails");
  await request.patch(`/api/rooms/${rooms.BEDROOM.id}`, { data: { category: "kitchen" } });
  await openProject(page, projectId);
  await selectFromList(page, "BEDROOM");
  await page.route("**/api/rooms/*", (route) =>
    route.request().method() === "PATCH"
      ? route.fulfill({ status: 500, contentType: "application/json", body: '{"detail":"boom"}' })
      : route.continue(),
  );
  await page.getByRole("button", { name: "Measure from drawing" }).click();
  await expect(page.getByText("boom")).toBeVisible();
  await expect(page.getByText(NONE)).toHaveCount(0);
});
