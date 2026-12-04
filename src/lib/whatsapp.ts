import { z } from "zod";
import { db } from "./db";
import { perform } from "./actions";
import { resolveDate } from "./time";
export const eventSchema = z.object({
  provider: z.string().min(1),
  accountId: z.string().min(1),
  groupId: z.string().min(1),
  senderId: z.string().min(1),
  messageId: z.string().min(1),
  text: z.string().max(4000),
  mentionId: z.string().optional(),
});
export async function handleAssignment(input: unknown) {
  const event = eventSchema.parse(input);
  if (
    event.groupId !== process.env.WHATSAPP_GROUP_ID ||
    !(process.env.WHATSAPP_APPROVED_SENDERS || "")
      .split(",")
      .includes(event.senderId)
  )
    return { state: "IGNORED", reason: "Group or sender not approved" };
  if (!/^TASK\b/.test(event.text))
    return { state: "IGNORED", reason: "Regular chat" };
  return db.$transaction(async (tx) => {
    const key = `${event.provider}:${event.accountId}:${event.messageId}`;
    await tx.$queryRaw`SELECT pg_advisory_xact_lock(hashtextextended(${key}, 0))::text`;
    const unique = {
      provider: event.provider,
      accountId: event.accountId,
      messageId: event.messageId,
    };
    const existing = await tx.incomingAssignment.findUnique({
      where: { provider_accountId_messageId: unique },
    });
    if (existing) return existing;
    const identity = event.mentionId
      ? await tx.whatsAppIdentity.findUnique({
          where: {
            provider_accountId_externalId: {
              provider: event.provider,
              accountId: event.accountId,
              externalId: event.mentionId,
            },
          },
          include: { user: true },
        })
      : null;
    const owner = await tx.user.findFirst({ where: { role: "OWNER" } });
    const match = event.text.match(
      /^TASK\s+@.+?\s+[—–-]\s+(.+?)(?:\s*\|\s*Due:\s*(.+))?$/i,
    );
    if (!identity || identity.user.role !== "EMPLOYEE" || !owner || !match)
      return tx.incomingAssignment.create({
        data: {
          ...event,
          state: "UNMATCHED",
          reason:
            "Verify the mention identity and TASK format before assigning.",
        },
      });
    let due;
    try {
      due = match[2] ? resolveDate(match[2], owner.timeZone) : null;
    } catch {
      return tx.incomingAssignment.create({
        data: {
          ...event,
          state: "UNMATCHED",
          reason: "Deadline needs clarification.",
        },
      });
    }
    const project = await tx.project.findFirst({
      where: { name: { equals: "Gandhari", mode: "insensitive" } },
    });
    const task = await perform(
      owner,
      {
        action: "assign_task",
        title: match[1],
        assigneeId: identity.userId,
        ...(/gandhari/i.test(match[1]) && project
          ? { projectId: project.id }
          : {}),
        ...(due?.instant
          ? { dueAt: due.instant }
          : due
            ? { dueDate: due.date }
            : {}),
      },
      tx,
      "WHATSAPP",
    );
    return tx.incomingAssignment.create({
      data: { ...event, state: "IMPORTED", taskId: task.id },
    });
  });
}
