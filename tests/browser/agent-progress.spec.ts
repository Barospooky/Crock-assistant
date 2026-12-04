import "dotenv/config";
import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { db } from "../../src/lib/db";
import { dispatchReminders } from "../../src/lib/reminders";
import { DateTime } from "luxon";
test.afterAll(() => db.$disconnect());
test("history resets, speech has no fake transcript, messages, desktop review and hours chart", async ({
  page,
  browser,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => {
    class FakeSpeech {
      lang = "";
      continuous = false;
      interimResults = false;
      onresult:
        ((event: { results: { transcript: string }[][] }) => void) | null =
        null;
      onerror = null;
      onend: (() => void) | null = null;
      start() {
        setTimeout(() => {
          this.onresult?.({
            results: [
              [{ transcript: "I reviewed the Hindi and Tamil subtitles." }],
            ],
          });
          this.onend?.();
        }, 30);
      }
      stop() {
        this.onend?.();
      }
      abort() {
        this.onend?.();
      }
    }
    Object.assign(window, { SpeechRecognition: FakeSpeech });
  });
  await page.goto("/login");
  await page.getByLabel("Email address").fill("owner@demo.local");
  await page.getByLabel("Password", { exact: true }).fill("DemoStudio!2026");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: /clarity/ })).toBeVisible();
  const headers = { Origin: new URL(page.url()).origin };
  const state = await (await page.request.get("/api/app")).json();
  await page.getByLabel("Selected day").fill("2026-11-30");
  await expect(page.getByText(/You’re viewing 30 November 2026/)).toBeVisible();
  await page
    .getByRole("button", { name: "Today", exact: true })
    .first()
    .click();
  await expect(page.getByLabel("Selected day")).toHaveValue(state.today);
  await page.getByLabel("Voice language").selectOption("hi");
  await page.getByRole("button", { name: "Start recording" }).click();
  await expect(page.getByLabel("Message your assistant")).toHaveValue(
    "I reviewed the Hindi and Tamil subtitles.",
  );
  await page.getByLabel("Voice language").selectOption("ta");
  expect(
    (await page.request.post("/api/transcribe", { headers })).status(),
  ).toBe(503);
  const recipient = await browser.newPage({
    viewport: { width: 390, height: 844 },
  });
  await recipient.goto("/login");
  await recipient.getByLabel("Email address").fill("barani@demo.local");
  await recipient
    .getByLabel("Password", { exact: true })
    .fill("DemoStudio!2026");
  await recipient.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    recipient.getByRole("heading", { name: /clarity/ }),
  ).toBeVisible();
  const marker = `Progress test ${Date.now()}`;
  const assignment = await page.request.post("/api/app", {
    headers,
    data: {
      kind: "manual",
      action: {
        action: "assign_task",
        title: marker,
        assigneeId: "demo-barani",
      },
    },
  });
  expect(assignment.status()).toBe(200);
  const task = await assignment.json();
  let deviceId = "";
  let reminderId = "";
  try {
    await page
      .getByLabel("Message your assistant")
      .fill(`Message Barani: ${marker}`);
    await page.getByRole("button", { name: "Preview", exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("in-app inbox only");
    await page.getByRole("button", { name: "Confirm & save" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await recipient
      .getByRole("button", { name: "Inbox", exact: true })
      .last()
      .click();
    await expect(
      recipient
        .locator(".reminder-row")
        .filter({ hasText: marker })
        .filter({ hasText: "Message from" }),
    ).toBeVisible({ timeout: 15000 });
    await recipient
      .getByRole("button", { name: "Work progress", exact: true })
      .last()
      .click();
    await recipient.getByLabel("Device name").fill(marker);
    await recipient.getByRole("button", { name: "Pair a device" }).click();
    const token = await recipient.getByLabel("Device token").inputValue();
    const devices = await db.desktopDevice.findMany({
      where: { name: marker },
    });
    deviceId = devices[0].id;
    const now = Date.now();
    const start = new Date(now - 120000),
      end = new Date(now - 60000);
    const sample = {
      id: randomUUID(),
      appName: `Editor-${marker}`,
      idle: false,
      startedAt: start.toISOString(),
      endedAt: end.toISOString(),
    };
    const upload = await recipient.request.post("/api/desktop", {
      headers: { Authorization: `Bearer ${token}` },
      data: { samples: [sample] },
    });
    expect(upload.status()).toBe(200);
    await expect(
      recipient.getByText(sample.appName, { exact: true }),
    ).toBeVisible({ timeout: 15000 });
    await recipient
      .getByLabel(`Task for ${sample.appName}`)
      .selectOption(task.id);
    await recipient
      .locator(".sample-group")
      .filter({ hasText: sample.appName })
      .getByRole("button", { name: /Review & submit/ })
      .click();
    await expect(
      recipient.locator(".hours-row").filter({ hasText: marker }),
    ).toContainText("0.02 h");
    await page
      .getByRole("button", { name: "Work progress", exact: true })
      .last()
      .click();
    await expect(
      page.locator(".hours-row").filter({ hasText: marker }),
    ).toContainText("0.02 h", { timeout: 15000 });
    await page.screenshot({
      path: "test-results/work-progress-mobile.png",
      fullPage: true,
    });
    const reminder = await db.reminder.create({
      data: {
        ownerId: "demo-owner",
        message: marker,
        scheduledAt: new Date(now - 1000),
      },
    });
    reminderId = reminder.id;
    await dispatchReminders();
    await page
      .getByRole("button", { name: "Inbox", exact: true })
      .last()
      .click();
    await expect(
      page
        .locator(".reminder-row")
        .filter({ hasText: marker })
        .filter({ hasText: "Reminder due" }),
    ).toBeVisible({ timeout: 15000 });
    const employeeData = await (await recipient.request.get("/api/app")).json();
    expect(
      employeeData.notifications.some(
        (n: { reminderId: string }) => n.reminderId === reminderId,
      ),
    ).toBe(false);
    expect(DateTime.fromISO(state.today).isValid).toBe(true);
  } finally {
    if (deviceId)
      await db.desktopDevice.deleteMany({ where: { id: deviceId } });
    if (reminderId) {
      await db.emailReceipt.deleteMany({ where: { id: reminderId } });
      await db.reminder.deleteMany({ where: { id: reminderId } });
    }
    await db.notification.deleteMany({
      where: { kind: "MESSAGE", body: marker },
    });
    await db.task.deleteMany({ where: { id: task.id } });
    await recipient.close();
  }
});
