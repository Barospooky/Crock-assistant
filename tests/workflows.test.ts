import "dotenv/config";
import { after, test } from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { DateTime } from "luxon";
import { db } from "../src/lib/db";
import {
  authorizedTask,
  dashboard,
  perform,
  updateTask,
  changeNoteVisibility,
} from "../src/lib/actions";
import { propose, confirm } from "../src/lib/assistant";
import { dispatchReminders } from "../src/lib/reminders";
import { handleAssignment } from "../src/lib/whatsapp";
import { localDay, resolveDate } from "../src/lib/time";
after(() => db.$disconnect());
test("local-day boundaries use the stored zone, including DST", () => {
  const range = localDay("2026-12-02", "Asia/Kolkata");
  assert.equal(range.gte.toISOString(), "2026-12-01T18:30:00.000Z");
  const dst = localDay("2026-03-08", "America/New_York");
  assert.equal(+dst.lt - +dst.gte, 23 * 3600000);
  assert.equal(
    resolveDate("Friday", "Asia/Kolkata", DateTime.fromISO("2026-12-02"))
      .instant,
    null,
  );
});
test("manual activity, task delivery, permissions, assistant confirmation, reminder and import workflows", async () => {
  assert.equal(
    process.env.DEMO_MODE,
    "true",
    "Only run integration tests against the demo database.",
  );
  const owner = await db.user.findUniqueOrThrow({
    where: { id: "demo-owner" },
  });
  const barani = await db.user.findUniqueOrThrow({
    where: { id: "demo-barani" },
  });
  const meera = await db.user.findUniqueOrThrow({
    where: { id: "demo-meera" },
  });
  const prefix = `test-${randomUUID()}`;
  const taskIds: string[] = [];
  const activityIds: string[] = [];
  const proposalIds: string[] = [];
  const reminderIds: string[] = [];
  let noteId = "";
  try {
    const yesterday = DateTime.now()
      .setZone(owner.timeZone)
      .minus({ days: 1 })
      .toISODate()!;
    const activity = await perform(owner, {
      action: "log_activity",
      description: `${prefix} Reviewed the Gandhari first cut`,
      happenedAt: `${yesterday}T23:59`,
      projectId: "gandhari",
    });
    activityIds.push(activity.id);
    const past = await dashboard(owner, yesterday);
    assert(past.activities.some((a) => a.id === activity.id));
    const today = await dashboard(
      owner,
      DateTime.now().setZone(owner.timeZone).toISODate()!,
    );
    assert(!today.activities.some((a) => a.id === activity.id));
    const task = await perform(owner, {
      action: "assign_task",
      title: `${prefix} Gandhari dialogue reel`,
      assigneeId: barani.id,
      dueDate: "2026-12-04",
    });
    taskIds.push(task.id);
    assert.equal((await authorizedTask(barani, task.id)).dueAt, null);
    await assert.rejects(() => authorizedTask(meera, task.id), /Not found/);
    await assert.rejects(
      () =>
        perform(barani, {
          action: "assign_task",
          title: "Unauthorized",
          assigneeId: meera.id,
        }),
      /Forbidden/,
    );
    await assert.rejects(
      () => updateTask(meera, task.id, { status: "IN_PROGRESS" }),
      /Not found/,
    );
    await updateTask(barani, task.id, { status: "IN_PROGRESS" });
    await assert.rejects(() =>
      updateTask(barani, task.id, {
        status: "READY_FOR_REVIEW",
        deliveryLink: "javascript:alert(1)",
      }),
    );
    await updateTask(barani, task.id, {
      status: "READY_FOR_REVIEW",
      deliveryLink: "https://example.com/delivery",
    });
    assert(
      (await dashboard(owner, yesterday)).tasks.some(
        (t) => t.id === task.id && t.status === "READY_FOR_REVIEW",
      ),
    );
    await assert.rejects(
      () => updateTask(barani, task.id, { status: "DONE" }),
      /not allowed/,
    );
    await updateTask(owner, task.id, { status: "DONE" });
    assert((await authorizedTask(owner, task.id)).completedAt);
    await updateTask(owner, task.id, { status: "IN_PROGRESS" });
    assert.equal((await authorizedTask(owner, task.id)).completedAt, null);
    const note = await perform(owner, {
      action: "save_note",
      title: prefix,
      body: "Private idea",
    });
    noteId = note.id;
    assert(
      !(await dashboard(barani, yesterday)).notes.some((n) => n.id === note.id),
    );
    await assert.rejects(
      () => changeNoteVisibility(barani, note.id, "TEAM"),
      /Not found/,
    );
    await changeNoteVisibility(owner, note.id, "TEAM");
    assert(
      (await dashboard(barani, yesterday)).notes.some((n) => n.id === note.id),
    );
    const proposal = await propose(
      owner,
      "I reviewed the Gandhari first cut this morning.",
    );
    assert(proposal.proposal);
    proposalIds.push(proposal.proposal.id);
    const [a, b] = await Promise.all([
      confirm(owner, proposal.proposal.id),
      confirm(owner, proposal.proposal.id),
    ]);
    assert.deepEqual(a, b);
    activityIds.push((a as { id: string }).id);
    await assert.rejects(
      () => confirm(barani, proposal.proposal!.id),
      /Not found/,
    );
    const relatedFixture = await db.task.create({
      data: {
        title: `${prefix} teaser first cut`,
        assigneeId: barani.id,
        assignedById: owner.id,
        status: "READY_FOR_REVIEW",
        deliveryLink: "https://example.com/test-review",
      },
    });
    taskIds.push(relatedFixture.id);
    const related = await propose(owner, `I reviewed ${relatedFixture.title}.`);
    assert(related.proposal);
    proposalIds.push(related.proposal.id);
    const relatedResult = (await confirm(owner, related.proposal.id)) as {
      id: string;
      relatedTask?: { id: string };
    };
    activityIds.push(relatedResult.id);
    assert.equal(relatedResult.relatedTask?.id, relatedFixture.id);
    assert.equal(
      (await authorizedTask(owner, relatedFixture.id)).status,
      "READY_FOR_REVIEW",
      "Activity logging must not complete a task automatically",
    );
    await db.user.create({
      data: {
        id: prefix,
        name: "Barani Kumar",
        email: `${prefix}@demo.local`,
        passwordHash: "not-a-login",
        role: "EMPLOYEE",
      },
    });
    const before = await db.task.count();
    const ambiguous = await propose(
      owner,
      "Assign the dialogue reel to Barani by Friday at 5 PM.",
    );
    assert(ambiguous.clarification);
    assert.equal(await db.task.count(), before);
    const reminderClarification = await propose(
      owner,
      "Remind me to review the poster later",
    );
    assert(reminderClarification.clarification);
    const recap = await propose(
      owner,
      "What did I do yesterday, and what is still pending?",
    );
    assert(recap.summary);
    assert(recap.summary.activities.some((a) => a.id === activity.id));
    assert(recap.summary.pending.some((t) => t.id === task.id));
    assert(recap.summary.delegated.some((t) => t.id === task.id));
    const reminder = await db.reminder.create({
      data: {
        ownerId: owner.id,
        message: prefix,
        scheduledAt: new Date(Date.now() - 1000),
      },
    });
    reminderIds.push(reminder.id);
    await Promise.all([dispatchReminders(), dispatchReminders()]);
    await dispatchReminders();
    assert.equal(
      await db.emailReceipt.count({ where: { id: reminder.id } }),
      1,
    );
    assert.equal(
      (await db.reminder.findUniqueOrThrow({ where: { id: reminder.id } }))
        .attemptCount,
      1,
    );
    const event = {
      provider: "sample",
      accountId: "local",
      groupId: "demo-creative-team",
      senderId: "demo-owner",
      messageId: prefix,
      text: "TASK @Barani — Revise the Gandhari poster | Due: Friday 5 PM",
      mentionId: "demo-barani-identity",
    };
    const [first, second] = await Promise.all([
      handleAssignment(event),
      handleAssignment(event),
    ]);
    assert.equal(first.state, "IMPORTED");
    assert.equal(second.state, "IMPORTED");
    assert("taskId" in first);
    taskIds.push(first.taskId!);
    assert("taskId" in second);
    assert.equal(first.taskId, second.taskId);
    assert.equal(
      (
        await handleAssignment({
          ...event,
          messageId: prefix + "-unknown",
          mentionId: "unknown",
        })
      ).state,
      "UNMATCHED",
    );
    assert.equal(
      (await handleAssignment({ ...event, senderId: "untrusted" })).state,
      "IGNORED",
    );
    assert.equal(
      (await handleAssignment({ ...event, text: "Hello team" })).state,
      "IGNORED",
    );
  } finally {
    await db.incomingAssignment.deleteMany({
      where: { messageId: { startsWith: prefix } },
    });
    await db.emailReceipt.deleteMany({ where: { id: { in: reminderIds } } });
    await db.reminder.deleteMany({ where: { id: { in: reminderIds } } });
    await db.proposal.deleteMany({ where: { id: { in: proposalIds } } });
    await db.activity.deleteMany({ where: { id: { in: activityIds } } });
    await db.task.deleteMany({ where: { id: { in: taskIds } } });
    if (noteId) await db.note.deleteMany({ where: { id: noteId } });
    await db.user.deleteMany({ where: { id: prefix } });
  }
});
