import { User } from "@prisma/client";
import { z } from "zod";
import { db } from "./db";
import { localInstant } from "./time";

export async function trackTime(user: User, input: unknown) {
  const data = z
    .discriminatedUnion("operation", [
      z.object({ operation: z.literal("start"), taskId: z.string().min(1) }),
      z.object({ operation: z.literal("stop"), entryId: z.string().min(1) }),
      z.object({
        operation: z.literal("save"),
        taskId: z.string().min(1),
        entryId: z.string().optional(),
        startedAt: z.string(),
        endedAt: z.string(),
        note: z.string().max(500).default(""),
      }),
    ])
    .parse(input);
  return db.$transaction(async (tx) => {
    await tx.$queryRaw`SELECT id FROM "User" WHERE id=${user.id} FOR UPDATE`;
    if (data.operation === "stop") {
      const entry = await tx.timeEntry.findFirst({
        where: { id: data.entryId, userId: user.id },
      });
      if (!entry) throw new Error("Not found");
      if (!entry.endedAt)
        await tx.timeEntry.update({
          where: { id: entry.id },
          data: { endedAt: new Date() },
        });
      return { message: "Timer stopped. Hours saved." };
    }
    await tx.$queryRaw`SELECT id FROM "Task" WHERE id=${data.taskId} FOR UPDATE`;
    const task = await tx.task.findFirst({
      where: { id: data.taskId, assigneeId: user.id },
    });
    if (!task) throw new Error("Not found");
    if (data.operation === "start") {
      if (!["TODO", "IN_PROGRESS"].includes(task.status))
        throw new Error("Only open tasks can be timed.");
      const running = await tx.timeEntry.findFirst({
        where: { userId: user.id, endedAt: null },
      });
      if (running?.taskId === task.id)
        return { message: "This timer is already running." };
      if (running)
        throw new Error(
          "Stop your current timer before starting another task.",
        );
      if (task.status === "TODO")
        await tx.task.update({
          where: { id: task.id },
          data: { status: "IN_PROGRESS" },
        });
      await tx.timeEntry.create({
        data: { userId: user.id, taskId: task.id, startedAt: new Date() },
      });
      return {
        message: "Timer started. Stop it when you finish or take a break.",
      };
    }
    const startedAt = localInstant(data.startedAt, user.timeZone),
      endedAt = localInstant(data.endedAt, user.timeZone);
    if (
      endedAt <= startedAt ||
      endedAt > new Date() ||
      +endedAt - +startedAt > 24 * 3600000
    )
      throw new Error(
        "Enter a past interval of up to 24 hours, with the end after the start.",
      );
    if (
      data.entryId &&
      !(await tx.timeEntry.findFirst({
        where: {
          id: data.entryId,
          userId: user.id,
          taskId: task.id,
          endedAt: { not: null },
        },
      }))
    )
      throw new Error(
        "Stop the timer before editing, or choose your own entry.",
      );
    const overlap = await tx.timeEntry.findFirst({
      where: {
        userId: user.id,
        ...(data.entryId ? { id: { not: data.entryId } } : {}),
        startedAt: { lt: endedAt },
        OR: [{ endedAt: null }, { endedAt: { gt: startedAt } }],
      },
    });
    if (overlap)
      throw new Error(
        "This interval overlaps another time entry. Correct that entry first.",
      );
    const fields = { startedAt, endedAt, note: data.note, source: "MANUAL" };
    if (data.entryId)
      await tx.timeEntry.update({ where: { id: data.entryId }, data: fields });
    else
      await tx.timeEntry.create({
        data: { ...fields, userId: user.id, taskId: task.id },
      });
    return { message: "Time entry saved." };
  });
}
export function secondsInRange(
  entry: { startedAt: Date; endedAt: Date | null },
  start: Date,
  end: Date,
  now: Date,
) {
  return Math.max(
    0,
    (Math.min(+(entry.endedAt ?? now), +end, +now) -
      Math.max(+entry.startedAt, +start)) /
      1000,
  );
}
