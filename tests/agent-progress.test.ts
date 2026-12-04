import "dotenv/config";
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { db } from "../src/lib/db";
import { perform, dashboard, updateTask } from "../src/lib/actions";
import {
  pairDevice,
  ingestDesktop,
  attributeDesktop,
  revokeDevice,
} from "../src/lib/desktop";
import { trackTime, secondsInRange } from "../src/lib/time-tracking";
import { dispatchReminders } from "../src/lib/reminders";
import { propose, confirm } from "../src/lib/assistant";
import { DateTime } from "luxon";
after(() => db.$disconnect());
test("reported intervals clip to the selected day", () => {
  assert.equal(
    secondsInRange(
      {
        startedAt: new Date("2026-12-03T18:00Z"),
        endedAt: new Date("2026-12-03T19:00Z"),
      },
      new Date("2026-12-03T18:30Z"),
      new Date("2026-12-04T18:30Z"),
      new Date("2026-12-04T00:00Z"),
    ),
    1800,
  );
});
test("desktop privacy scope, review, timer permissions, messages and reminder notifications", async () => {
  assert.equal(process.env.EMAIL_PROVIDER, "mock");
  const owner = await db.user.findUniqueOrThrow({
    where: { id: "demo-owner" },
  });
  const key = randomUUID();
  const user = await db.user.create({
    data: {
      name: `Editor ${key}`,
      email: `${key}@demo.local`,
      passwordHash: "not-a-login",
    },
  });
  const other = await db.user.create({
    data: {
      name: "Other test editor",
      email: `other-${key}@demo.local`,
      passwordHash: "not-a-login",
    },
  });
  const taskIds: string[] = [];
  const proposalIds: string[] = [];
  const reminders: string[] = [];
  try {
    const task = await perform(owner, {
      action: "assign_task",
      title: `Desktop task ${key}`,
      assigneeId: user.id,
    });
    taskIds.push(task.id);
    assert.equal(
      await db.notification.count({
        where: { taskId: task.id, userId: user.id, kind: "ASSIGNMENT" },
      }),
      1,
    );
    const device = await pairDevice(user, "Test laptop");
    const tokenRecord = await db.desktopDevice.findUniqueOrThrow({
      where: { id: device.deviceId },
    });
    assert.notEqual(tokenRecord.tokenHash, device.token);
    const now = Date.now();
    const sample = {
      id: randomUUID(),
      appName: "editor.exe",
      idle: false,
      startedAt: new Date(now - 120000).toISOString(),
      endedAt: new Date(now - 60000).toISOString(),
    };
    await assert.rejects(
      () => ingestDesktop("wrong", [sample]),
      /Unauthenticated/,
    );
    await assert.rejects(() =>
      ingestDesktop(device.token, [
        { ...sample, windowTitle: "must never be accepted" },
      ]),
    );
    assert.deepEqual(await ingestDesktop(device.token, [sample]), {
      accepted: 1,
    });
    assert.deepEqual(await ingestDesktop(device.token, [sample]), {
      accepted: 0,
    });
    await assert.rejects(
      () => ingestDesktop(device.token, [{ ...sample, id: randomUUID() }]),
      /Overlapping/,
    );
    await assert.rejects(
      () =>
        attributeDesktop(other, { taskId: task.id, sampleIds: [sample.id] }),
      /Not found/,
    );
    const day = DateTime.now().setZone(user.timeZone).toISODate()!;
    assert.equal(
      (await dashboard(user, day)).timeEntries.length,
      0,
      "Raw samples must not automatically become worked hours",
    );
    await attributeDesktop(user, { taskId: task.id, sampleIds: [sample.id] });
    const reviewed = await db.timeEntry.findFirstOrThrow({
      where: { taskId: task.id },
    });
    assert.equal(reviewed.source, "DESKTOP_REVIEWED");
    assert.equal(+reviewed.endedAt! - +reviewed.startedAt, 60000);
    await assert.rejects(
      () => attributeDesktop(user, { taskId: task.id, sampleIds: [sample.id] }),
      /unsubmitted/,
    );
    assert.equal((await dashboard(other, day)).timeEntries.length, 0);
    assert.equal((await dashboard(other, day)).desktopSamples.length, 0);
    await assert.rejects(
      () => trackTime(other, { operation: "start", taskId: task.id }),
      /Not found/,
    );
    await Promise.all([
      trackTime(user, { operation: "start", taskId: task.id }),
      trackTime(user, { operation: "start", taskId: task.id }),
    ]);
    assert.equal(
      await db.timeEntry.count({ where: { userId: user.id, endedAt: null } }),
      1,
    );
    const running = await db.timeEntry.findFirstOrThrow({
      where: { userId: user.id, endedAt: null },
    });
    await assert.rejects(
      () => trackTime(other, { operation: "stop", entryId: running.id }),
      /Not found/,
    );
    await updateTask(user, task.id, {
      status: "READY_FOR_REVIEW",
      deliveryLink: "https://example.com/review",
    });
    assert(
      (await db.timeEntry.findUniqueOrThrow({ where: { id: running.id } }))
        .endedAt,
    );
    await trackTime(user, {
      operation: "save",
      taskId: task.id,
      startedAt: new Date(now - 3600000).toISOString(),
      endedAt: new Date(now - 1800000).toISOString(),
      note: "Manual correction",
    });
    await assert.rejects(
      () =>
        trackTime(user, {
          operation: "save",
          taskId: task.id,
          startedAt: sample.startedAt,
          endedAt: sample.endedAt,
        }),
      /overlap/,
    );
    const idle = {
      ...sample,
      id: randomUUID(),
      idle: true,
      startedAt: new Date(now - 60000).toISOString(),
      endedAt: new Date(now - 30000).toISOString(),
    };
    await ingestDesktop(device.token, [idle]);
    await assert.rejects(
      () => attributeDesktop(user, { taskId: task.id, sampleIds: [idle.id] }),
      /active samples/,
    );
    const message = await propose(
      owner,
      `Message ${user.name}: Please review the final cut.`,
    );
    assert(message.proposal);
    proposalIds.push(message.proposal.id);
    await confirm(owner, message.proposal.id);
    await confirm(owner, message.proposal.id);
    assert.equal(
      await db.notification.count({
        where: { userId: user.id, kind: "MESSAGE" },
      }),
      1,
    );
    const reminder = await db.reminder.create({
      data: {
        ownerId: user.id,
        message: "Due now",
        scheduledAt: new Date(now - 1000),
      },
    });
    reminders.push(reminder.id);
    await dispatchReminders();
    await dispatchReminders();
    assert.equal(
      await db.notification.count({
        where: { reminderId: reminder.id, userId: user.id },
      }),
      1,
    );
    await revokeDevice(user, device.deviceId);
    await assert.rejects(
      () => ingestDesktop(device.token, [sample]),
      /Unauthenticated/,
    );
  } finally {
    await db.proposal.deleteMany({ where: { id: { in: proposalIds } } });
    await db.emailReceipt.deleteMany({ where: { id: { in: reminders } } });
    await db.reminder.deleteMany({ where: { id: { in: reminders } } });
    await db.task.deleteMany({ where: { id: { in: taskIds } } });
    await db.user.deleteMany({ where: { id: { in: [user.id, other.id] } } });
  }
});
