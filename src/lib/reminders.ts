import { randomUUID } from "node:crypto";
import { db } from "./db";
export async function dispatchReminders() {
  const claimed = await db.$transaction(
    async (tx) => {
      const rows = await tx.$queryRaw<
        { id: string }[]
      >`SELECT id FROM "Reminder" WHERE "scheduledAt" <= (NOW() AT TIME ZONE 'UTC') AND "nextAttemptAt" <= (NOW() AT TIME ZONE 'UTC') AND "attemptCount" < 5 AND (state IN ('PENDING','FAILED') OR (state = 'PROCESSING' AND "lockedAt" < (NOW() AT TIME ZONE 'UTC') - INTERVAL '10 minutes')) ORDER BY "scheduledAt" FOR UPDATE SKIP LOCKED LIMIT 20`;
      if (!rows.length) return [];
      await tx.reminder.updateMany({
        where: { id: { in: rows.map((r) => r.id) } },
        data: {
          state: "PROCESSING",
          lockedAt: new Date(),
          attemptCount: { increment: 1 },
        },
      });
      return tx.reminder.findMany({
        where: { id: { in: rows.map((r) => r.id) } },
        include: { owner: true },
      });
    },
    { maxWait: 10000, timeout: 15000 },
  );
  let sent = 0;
  let failed = 0;
  for (const reminder of claimed) {
    try {
      await db.notification.upsert({
        where: { reminderId: reminder.id },
        create: {
          userId: reminder.ownerId,
          kind: "REMINDER",
          title: "Reminder due",
          body: reminder.message,
          reminderId: reminder.id,
        },
        update: {},
      });
      if (process.env.EMAIL_PROVIDER === "resend") {
        if (!process.env.EMAIL_API_KEY || !process.env.EMAIL_FROM)
          throw new Error("Email credentials missing.");
        const response = await fetch("https://api.resend.com/emails", {
          method: "POST",
          signal: AbortSignal.timeout(20000),
          headers: {
            Authorization: `Bearer ${process.env.EMAIL_API_KEY}`,
            "Content-Type": "application/json",
            "Idempotency-Key": `reminder-${reminder.id}`,
          },
          body: JSON.stringify({
            from: process.env.EMAIL_FROM,
            to: [reminder.owner.email],
            subject: "Your Daily Assistant reminder",
            text: reminder.message,
          }),
        });
        if (!response.ok)
          throw new Error(`Email provider returned ${response.status}`);
      } else {
        await db.emailReceipt.upsert({
          where: { id: reminder.id },
          create: {
            id: reminder.id,
            to: reminder.owner.email,
            message: reminder.message,
          },
          update: {},
        });
      }
      await db.reminder.update({
        where: { id: reminder.id },
        data: {
          state: "SENT",
          deliveredAt: new Date(),
          lockedAt: null,
          lastError: null,
        },
      });
      sent++;
    } catch (error) {
      await db.reminder.update({
        where: { id: reminder.id },
        data: {
          state: "FAILED",
          lockedAt: null,
          lastError: error instanceof Error ? error.message : "Delivery failed",
          nextAttemptAt: new Date(
            Date.now() + Math.min(60, 2 ** reminder.attemptCount) * 60000,
          ),
        },
      });
      failed++;
    }
  }
  return { runId: randomUUID(), claimed: claimed.length, sent, failed };
}
