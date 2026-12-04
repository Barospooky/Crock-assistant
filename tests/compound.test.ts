import "dotenv/config";
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { DateTime } from "luxon";
import { randomUUID } from "node:crypto";
import { db } from "../src/lib/db";
import { propose, confirm } from "../src/lib/assistant";
import { resolveDate } from "../src/lib/time";
import { dispatchReminders } from "../src/lib/reminders";
after(() => db.$disconnect());
test("relative minutes cross a local midnight and remain exact", () => {
  const now = DateTime.fromISO("2026-12-04T23:58:12.345", {
    zone: "Asia/Kolkata",
  });
  const result = resolveDate("in five minutes", "Asia/Kolkata", now);
  assert.equal(result.date, "2026-12-05");
  assert.equal(
    DateTime.fromISO(result.instant!).toMillis() - now.toMillis(),
    300000,
  );
  assert.throws(() => resolveDate("in zero minutes", "Asia/Kolkata", now));
});
test("compound preview is editable, atomic, permission-checked and idempotent", async () => {
  assert.equal(process.env.DEMO_MODE, "true");
  const owner = await db.user.findUniqueOrThrow({
    where: { id: "demo-owner" },
  });
  const employee = await db.user.findUniqueOrThrow({
    where: { id: "demo-barani" },
  });
  const key = `compound-${randomUUID()}`;
  const proposals: string[] = [];
  try {
    const before = Date.now();
    const result = await propose(
      owner,
      `I reviewed the Gandhari first cut ${key}. Remind me in five minutes to send feedback.`,
    );
    assert(result.proposal);
    proposals.push(result.proposal.id);
    const actions = result.proposal.actions;
    assert.equal(actions.length, 2);
    assert.equal(actions[0].action, "log_activity");
    assert.equal(actions[1].action, "create_reminder");
    if (
      actions[0].action !== "log_activity" ||
      actions[1].action !== "create_reminder"
    )
      throw new Error("Wrong actions");
    assert(!actions[0].description.includes("Remind me"));
    const deadline = DateTime.fromISO(actions[1].scheduledAt).toMillis();
    assert(deadline >= before + 300000 && deadline <= Date.now() + 300000);
    assert.equal(
      await db.activity.count({ where: { description: { contains: key } } }),
      0,
    );
    await assert.rejects(
      () => confirm(employee, result.proposal!.id, actions),
      /Not found/,
    );
    await assert.rejects(
      () => confirm(owner, result.proposal!.id, [actions[0]]),
      /count and types/,
    );
    const invalid = [
      actions[0],
      { ...actions[1], scheduledAt: "2000-01-01T12:00:00Z" },
    ];
    await assert.rejects(
      () => confirm(owner, result.proposal!.id, invalid),
      /future/,
    );
    assert.equal(
      await db.activity.count({ where: { description: { contains: key } } }),
      0,
      "Second action failure must roll back the first",
    );
    const edited = [
      { ...actions[0], description: `Edited review ${key}` },
      { ...actions[1], message: `Edited feedback ${key}` },
    ];
    const [first, second] = await Promise.all([
      confirm(owner, result.proposal.id, edited),
      confirm(owner, result.proposal.id, edited),
    ]);
    assert.deepEqual(first, second);
    assert.equal(
      await db.activity.count({
        where: { description: `Edited review ${key}` },
      }),
      1,
    );
    const saved = await db.reminder.findMany({
      where: { message: `Edited feedback ${key}` },
    });
    assert.equal(saved.length, 1);
    assert.equal(saved[0].scheduledAt.getTime(), deadline);
    await dispatchReminders();
    assert.equal(
      (await db.reminder.findUniqueOrThrow({ where: { id: saved[0].id } }))
        .state,
      "PENDING",
      "A future UTC deadline must not dispatch early on a non-UTC PostgreSQL server",
    );
    await db.proposal.update({
      where: { id: result.proposal.id },
      data: { expiresAt: new Date(0) },
    });
    assert.deepEqual(
      await confirm(owner, result.proposal.id, invalid),
      first,
      "Committed retries return the original result even after expiry",
    );
    const recap = await propose(owner, "What did I do today?");
    assert(
      recap.summary?.activities.some(
        (a) => a.description === `Edited review ${key}`,
      ),
    );
    const unresolved = await propose(
      owner,
      `I reviewed ${key}. Remind me later to send feedback.`,
    ).catch(() => null);
    assert(!unresolved || !("proposal" in unresolved));
  } finally {
    await db.proposal.deleteMany({ where: { id: { in: proposals } } });
    await db.activity.deleteMany({ where: { description: { contains: key } } });
    const reminders = await db.reminder.findMany({
      where: { message: { contains: key } },
      select: { id: true },
    });
    await db.emailReceipt.deleteMany({
      where: { id: { in: reminders.map((r) => r.id) } },
    });
    await db.reminder.deleteMany({ where: { message: { contains: key } } });
  }
});
