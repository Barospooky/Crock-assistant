import { createHash, randomBytes } from "node:crypto";
import { User } from "@prisma/client";
import { z } from "zod";
import { db } from "./db";
const digest = (token: string) =>
  createHash("sha256").update(token).digest("hex");
export async function pairDevice(user: User, name: unknown) {
  const label = z.string().trim().min(1).max(80).parse(name);
  const token = randomBytes(32).toString("hex");
  const device = await db.desktopDevice.create({
    data: { userId: user.id, name: label, tokenHash: digest(token) },
  });
  return {
    deviceId: device.id,
    token,
    message:
      "Device paired. Copy this token into your desktop companion; it is shown only once.",
  };
}
export async function revokeDevice(user: User, id: string) {
  const result = await db.desktopDevice.updateMany({
    where: { id, userId: user.id },
    data: { revokedAt: new Date() },
  });
  if (!result.count) throw new Error("Not found");
  return { message: "Device access revoked." };
}
const sampleSchema = z
  .object({
    id: z.uuid(),
    appName: z.string().trim().min(1).max(120),
    idle: z.boolean(),
    startedAt: z.iso.datetime(),
    endedAt: z.iso.datetime(),
  })
  .strict();
export async function ingestDesktop(token: string, input: unknown) {
  const samples = z.array(sampleSchema).min(1).max(100).parse(input);
  const device = await db.desktopDevice.findFirst({
    where: { tokenHash: digest(token), revokedAt: null },
  });
  if (!device) throw new Error("Unauthenticated");
  return db.$transaction(async (tx) => {
    await tx.$queryRaw`SELECT id FROM "DesktopDevice" WHERE id=${device.id} FOR UPDATE`;
    if (
      !(await tx.desktopDevice.findFirst({
        where: { id: device.id, revokedAt: null },
      }))
    )
      throw new Error("Unauthenticated");
    let accepted = 0;
    for (const sample of samples) {
      const startedAt = new Date(sample.startedAt),
        endedAt = new Date(sample.endedAt);
      if (
        +endedAt <= +startedAt ||
        +endedAt - +startedAt > 120000 ||
        +endedAt > Date.now() + 5000 ||
        +startedAt < Date.now() - 7 * 86400000
      )
        throw new Error(
          "Samples must be recent intervals of at most two minutes. Check the laptop clock.",
        );
      const existing = await tx.desktopSample.findUnique({
        where: { id: sample.id },
      });
      if (existing) {
        if (existing.deviceId !== device.id)
          throw new Error("Sample ID conflict.");
        continue;
      }
      if (
        await tx.desktopSample.findFirst({
          where: {
            deviceId: device.id,
            startedAt: { lt: endedAt },
            endedAt: { gt: startedAt },
          },
        })
      )
        throw new Error("Overlapping samples are not allowed.");
      await tx.desktopSample.create({
        data: { ...sample, deviceId: device.id, startedAt, endedAt },
      });
      accepted++;
    }
    await tx.desktopDevice.update({
      where: { id: device.id },
      data: { lastSeenAt: new Date() },
    });
    return { accepted };
  });
}
export async function attributeDesktop(user: User, input: unknown) {
  const data = z
    .object({
      taskId: z.string(),
      sampleIds: z.array(z.string()).min(1).max(500),
    })
    .parse(input);
  return db.$transaction(async (tx) => {
    await tx.$queryRaw`SELECT id FROM "User" WHERE id=${user.id} FOR UPDATE`;
    if (
      !(await tx.task.findFirst({
        where: { id: data.taskId, assigneeId: user.id },
      }))
    )
      throw new Error("Not found");
    const samples = await tx.desktopSample.findMany({
      where: {
        id: { in: data.sampleIds },
        device: { userId: user.id },
        idle: false,
        timeEntryId: null,
      },
      orderBy: { startedAt: "asc" },
    });
    if (samples.length !== new Set(data.sampleIds).size)
      throw new Error("Choose only your unsubmitted active samples.");
    for (const sample of samples) {
      if (
        await tx.timeEntry.findFirst({
          where: {
            userId: user.id,
            startedAt: { lt: sample.endedAt },
            OR: [{ endedAt: null }, { endedAt: { gt: sample.startedAt } }],
          },
        })
      )
        throw new Error(
          "These samples overlap previously logged time. Review your entries first.",
        );
      const entry = await tx.timeEntry.create({
        data: {
          userId: user.id,
          taskId: data.taskId,
          startedAt: sample.startedAt,
          endedAt: sample.endedAt,
          source: "DESKTOP_REVIEWED",
          note: `Reviewed application activity: ${sample.appName}`,
        },
      });
      await tx.desktopSample.update({
        where: { id: sample.id },
        data: { timeEntryId: entry.id },
      });
    }
    return {
      message: `Submitted ${samples.length} reviewed activity intervals to the task.`,
    };
  });
}
