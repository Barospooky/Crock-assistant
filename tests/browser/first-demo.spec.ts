import "dotenv/config";
import { test, expect } from "@playwright/test";
import { db } from "../../src/lib/db";
import { dispatchReminders } from "../../src/lib/reminders";

test("first demo: two editable actions, exact five-minute deadline, recap and one mock delivery", async ({
  page,
}) => {
  test.setTimeout(420000);
  expect(process.env.DEMO_MODE).toBe("true");
  expect(process.env.EMAIL_PROVIDER).toBe("mock");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/login");
  await page.getByLabel("Email address").fill("owner@demo.local");
  await page.getByLabel("Password", { exact: true }).fill("DemoStudio!2026");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: /clarity/ })).toBeVisible();
  const before = Date.now();
  await page
    .getByLabel("Message your assistant")
    .fill(
      "I reviewed the Gandhari first cut. Remind me in five minutes to send feedback.",
    );
  const proposed = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/app") &&
      r.request().postDataJSON()?.kind === "propose",
  );
  await page.getByRole("button", { name: "Preview", exact: true }).click();
  const { proposal } = await (await proposed).json();
  const deadline = new Date(proposal.actions[1].scheduledAt).getTime();
  expect(deadline).toBeGreaterThanOrEqual(before + 300000);
  expect(deadline).toBeLessThanOrEqual(Date.now() + 300000);
  const dialog = page.getByRole("dialog", { name: "Review 2 actions" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("Activity description")).toHaveValue(
    "I reviewed the Gandhari first cut",
  );
  await expect(dialog.getByLabel("Reminder message")).toHaveValue(
    "send feedback",
  );
  const localTime = await dialog.getByLabel("Reminder time").inputValue();
  expect(localTime).toBeTruthy();
  await dialog
    .getByLabel("Reminder message")
    .fill("send feedback to the editing team");
  await page.screenshot({
    path: "test-results/first-demo-preview.png",
    fullPage: true,
  });
  const saved = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/app") &&
      r.request().postDataJSON()?.kind === "confirm",
  );
  await dialog.getByRole("button", { name: "Confirm & save both" }).click();
  const response = await saved;
  expect(response.status()).toBe(200);
  const body = response.request().postDataJSON();
  const result = await response.json();
  const activityId = result.results[0].id;
  const reminderId = result.results[1].id;
  await expect(dialog).toHaveCount(0);
  await expect(page.locator(`#activity-${activityId}`)).toContainText(
    "I reviewed the Gandhari first cut",
  );
  const reminder = await db.reminder.findUniqueOrThrow({
    where: { id: reminderId },
  });
  expect(reminder.scheduledAt.getTime()).toBe(deadline);
  expect(reminder.message).toBe("send feedback to the editing team");
  const headers = { Origin: new URL(page.url()).origin };
  const repeats = await Promise.all([
    page.request.post("/api/app", { headers, data: body }),
    page.request.post("/api/app", { headers, data: body }),
  ]);
  for (const retry of repeats) {
    expect(retry.status()).toBe(200);
    expect(await retry.json()).toEqual(result);
  }
  expect(
    await db.activity.count({
      where: {
        authorId: "demo-owner",
        happenedAt: new Date(proposal.actions[0].happenedAt),
      },
    }),
  ).toBe(1);
  expect(
    await db.reminder.count({
      where: { ownerId: "demo-owner", scheduledAt: new Date(deadline) },
    }),
  ).toBe(1);
  await page.getByLabel("Message your assistant").fill("What did I do today?");
  await page.getByRole("button", { name: "Preview", exact: true }).click();
  const recap = page.getByRole("dialog");
  await expect(
    recap
      .getByRole("link", {
        name: "I reviewed the Gandhari first cut",
        exact: true,
      })
      .first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "Close recap" }).click();
  console.log(
    `Verified preview, save, concurrent retry, and recap. Waiting for the real five-minute deadline: ${reminder.scheduledAt.toISOString()}`,
  );
  await expect
    .poll(
      async () => {
        await Promise.all([dispatchReminders(), dispatchReminders()]);
        return (
          await db.reminder.findUniqueOrThrow({ where: { id: reminderId } })
        ).state;
      },
      { timeout: 330000, intervals: [5000, 10000] },
    )
    .toBe("SENT");
  await dispatchReminders();
  expect(await db.emailReceipt.count({ where: { id: reminderId } })).toBe(1);
  const delivered = await db.reminder.findUniqueOrThrow({
    where: { id: reminderId },
  });
  expect(delivered.attemptCount).toBe(1);
  expect(delivered.deliveredAt!.getTime()).toBeGreaterThanOrEqual(deadline);
  await page.reload();
  await page
    .getByRole("button", { name: "Reminders", exact: true })
    .last()
    .click();
  await expect(
    page
      .locator(".reminder-row")
      .filter({ hasText: "send feedback to the editing team" })
      .filter({ hasText: "sent" })
      .first(),
  ).toBeVisible();
  console.log(
    "Mock delivery verified: one receipt, one attempt, delivered after the scheduled time.",
  );
});
test.afterAll(() => db.$disconnect());
