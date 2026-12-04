import { test, expect, Page } from "@playwright/test";
async function login(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("DemoStudio!2026");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: /clarity|look back/ }),
  ).toBeVisible();
}
test("mobile owner capture, employee delivery, review, private backend access, and recap", async ({
  browser,
}) => {
  const ownerContext = await browser.newContext({
    viewport: { width: 390, height: 844 },
  });
  const owner = await ownerContext.newPage();
  const activityTitle = `Browser verified Gandhari review ${Date.now()}`;
  await login(owner, "owner@demo.local");
  await expect(
    owner.getByRole("heading", { name: "What I did", exact: true }),
  ).toBeVisible();
  expect(
    await owner.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await owner.screenshot({
    path: "test-results/mobile-today.png",
    fullPage: true,
  });
  const wave = Buffer.alloc(16044);
  wave.write("RIFF");
  wave.writeUInt32LE(16036, 4);
  wave.write("WAVEfmt ", 8);
  wave.writeUInt32LE(16, 16);
  wave.writeUInt16LE(1, 20);
  wave.writeUInt16LE(1, 22);
  wave.writeUInt32LE(8000, 24);
  wave.writeUInt32LE(16000, 28);
  wave.writeUInt16LE(2, 32);
  wave.writeUInt16LE(16, 34);
  wave.write("data", 36);
  wave.writeUInt32LE(16000, 40);
  const speech = await owner.request.post("/api/transcribe", {
    headers: { Origin: new URL(owner.url()).origin },
    multipart: {
      duration: "1",
      audio: { name: "sample.wav", mimeType: "audio/wav", buffer: wave },
    },
  });
  expect(speech.status()).toBe(503);
  expect((await speech.json()).error).toContain("not configured");
  expect((await owner.request.post("/api/cron/reminders")).status()).toBe(401);
  await owner
    .getByRole("button", { name: "Log activity", exact: true })
    .click();
  await owner.getByLabel("What did you do?").fill(activityTitle);
  await owner.getByRole("button", { name: "Save", exact: true }).click();
  await expect(owner.getByText(activityTitle, { exact: true })).toBeVisible();
  await owner
    .getByLabel("Message your assistant")
    .fill("I reviewed the Gandhari first cut this morning.");
  await owner.getByRole("button", { name: "Preview", exact: true }).click();
  await expect(owner.getByRole("dialog")).toBeVisible();
  await owner.getByRole("button", { name: "Confirm & save" }).click();
  await expect(owner.getByRole("dialog")).toHaveCount(0);
  const title = `Browser delivery ${Date.now()}`;
  await owner
    .getByRole("button", { name: "Assign a task", exact: true })
    .click();
  await owner.getByLabel("Task title").fill(title);
  await owner
    .getByLabel("Assign to", { exact: true })
    .selectOption("demo-barani");
  await owner.getByRole("button", { name: "Save", exact: true }).click();
  await expect(owner.getByRole("dialog")).toHaveCount(0);
  const employeeContext = await browser.newContext({
    viewport: { width: 390, height: 844 },
  });
  const employee = await employeeContext.newPage();
  await login(employee, "barani@demo.local");
  await employee
    .getByRole("button", { name: "My tasks", exact: true })
    .last()
    .click();
  const task = employee.locator(".task-card").filter({ hasText: title });
  await expect(task).toBeVisible();
  await task.getByRole("button", { name: "Start task" }).click();
  await task
    .getByRole("textbox", { name: `Delivery link for ${title}` })
    .fill("https://example.com/browser-delivery");
  await task.getByRole("button", { name: "Submit for review" }).click();
  await expect(
    task.getByText("Ready for review", { exact: true }),
  ).toBeVisible();
  const privateNote = await (
    await owner.request.post("/api/app", {
      headers: { Origin: new URL(owner.url()).origin },
      data: {
        kind: "manual",
        action: {
          action: "save_note",
          title: `Browser private ${Date.now()}`,
          body: "Private fixture",
        },
      },
    })
  ).json();
  expect(
    (await employee.request.get(`/api/app?note=${privateNote.id}`)).status(),
  ).toBe(404);
  expect(
    (await employee.request.get("/api/app?task=demo-poster")).status(),
  ).toBe(404);
  const denied = await employee.request.post("/api/app", {
    headers: { Origin: new URL(employee.url()).origin },
    data: {
      kind: "manual",
      action: {
        action: "assign_task",
        title: "Unauthorized",
        assigneeId: "demo-meera",
      },
    },
  });
  expect(denied.status()).toBe(403);
  await employee.screenshot({
    path: "test-results/mobile-employee.png",
    fullPage: true,
  });
  await owner.reload();
  const ready = owner
    .locator(".review-section .task-card")
    .filter({ hasText: title });
  await expect(ready).toBeVisible();
  await ready.getByRole("button", { name: "Mark done" }).click();
  await expect(ready).toHaveCount(0);
  await owner
    .getByLabel("Message your assistant")
    .fill("What did I do yesterday, and what is still pending?");
  await owner.getByRole("button", { name: "Preview", exact: true }).click();
  await expect(
    owner.getByRole("heading", { name: "Currently pending · all dates" }),
  ).toBeVisible();
  await owner.getByRole("button", { name: "Close recap" }).click();
  await owner.setViewportSize({ width: 1440, height: 1100 });
  await owner.screenshot({
    path: "test-results/desktop-today.png",
    fullPage: true,
  });
  await employee
    .getByRole("button", { name: "Sign out", exact: true })
    .last()
    .click();
  await expect(
    employee.getByRole("heading", { name: "Welcome back." }),
  ).toBeVisible();
  await ownerContext.close();
  await employeeContext.close();
});
