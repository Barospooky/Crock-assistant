import { Prisma, User } from "@prisma/client";
import { z } from "zod";
import { db } from "./db";
import { localDay, localInstant } from "./time";
import { DateTime } from "luxon";
const text = z.string().trim().min(1).max(4000);
const optionalId = z.string().min(1).optional();
export const actionSchema = z.discriminatedUnion("action", [
  z.object({
    action: z.literal("log_activity"),
    description: text,
    category: z.enum(["WORK", "PERSONAL"]).default("WORK"),
    happenedAt: text,
    projectId: optionalId,
    relatedTaskId: optionalId,
  }),
  z.object({
    action: z.literal("save_note"),
    title: text,
    body: text,
    visibility: z.enum(["PRIVATE", "TEAM"]).default("PRIVATE"),
    projectId: optionalId,
  }),
  z.object({
    action: z.literal("send_message"),
    recipientId: text,
    message: text,
  }),
  z.object({
    action: z.literal("create_reminder"),
    message: text,
    scheduledAt: text,
  }),
  z
    .object({
      action: z.literal("assign_task"),
      title: text,
      description: z.string().max(4000).default(""),
      assigneeId: text,
      projectId: optionalId,
      dueAt: z.string().optional(),
      dueDate: z
        .string()
        .regex(/^\d{4}-\d{2}-\d{2}$/)
        .optional(),
    })
    .refine(
      (v) => !(v.dueAt && v.dueDate),
      "Choose either a date or a date and time.",
    ),
]);
export type Action = z.infer<typeof actionSchema>;
export function ownerOnly(user: User) {
  if (user.role !== "OWNER") throw new Error("Forbidden");
}
export async function perform(
  user: User,
  input: unknown,
  tx: Prisma.TransactionClient = db,
  source = "MANUAL",
) {
  const data = actionSchema.parse(input);
  if (data.action === "send_message") {
    const recipient = await tx.user.findUnique({
      where: { id: data.recipientId },
    });
    if (!recipient) throw new Error("Choose a current team member.");
    const notification = await tx.notification.create({
      data: {
        userId: recipient.id,
        kind: "MESSAGE",
        title: `Message from ${user.name}`,
        body: data.message,
      },
    });
    return {
      id: notification.id,
      message: `Message delivered to ${recipient.name}'s in-app inbox.`,
    };
  }
  if (
    "projectId" in data &&
    data.projectId &&
    !(await tx.project.findUnique({ where: { id: data.projectId } }))
  )
    throw new Error("Project not found.");
  if (data.action === "log_activity") {
    const { action: _action, happenedAt, ...fields } = data;
    void _action;
    if (fields.relatedTaskId)
      await authorizedTask(user, fields.relatedTaskId, tx);
    const record = await tx.activity.create({
      data: {
        ...fields,
        authorId: user.id,
        happenedAt: localInstant(happenedAt, user.timeZone),
      },
    });
    const related = fields.relatedTaskId
      ? await authorizedTask(user, fields.relatedTaskId, tx)
      : null;
    return {
      id: record.id,
      message: "Activity added to What I Did.",
      ...(related &&
      user.role === "OWNER" &&
      related.status === "READY_FOR_REVIEW"
        ? { relatedTask: { id: related.id, title: related.title } }
        : {}),
    };
  }
  if (data.action === "save_note") {
    const { action: _action, ...fields } = data;
    void _action;
    const record = await tx.note.create({
      data: { ...fields, authorId: user.id },
    });
    return {
      id: record.id,
      message: `Note saved · ${record.visibility === "PRIVATE" ? "Only you" : "Shared with team"}.`,
    };
  }
  if (data.action === "create_reminder") {
    const scheduledAt = localInstant(data.scheduledAt, user.timeZone);
    if (scheduledAt <= new Date())
      throw new Error("Choose a reminder time in the future.");
    const record = await tx.reminder.create({
      data: { ownerId: user.id, message: data.message, scheduledAt },
    });
    return { id: record.id, message: "Private reminder scheduled." };
  }
  ownerOnly(user);
  const assignee = await tx.user.findUnique({ where: { id: data.assigneeId } });
  if (!assignee || assignee.role !== "EMPLOYEE")
    throw new Error("Choose a current employee.");
  if (data.dueDate) localDay(data.dueDate, user.timeZone);
  const record = await tx.task.create({
    data: {
      title: data.title,
      description: data.description,
      assigneeId: assignee.id,
      assignedById: user.id,
      projectId: data.projectId,
      dueAt: data.dueAt ? localInstant(data.dueAt, user.timeZone) : null,
      dueDate: data.dueDate,
      assignmentSource: source,
    },
  });
  await tx.notification.create({
    data: {
      userId: assignee.id,
      kind: "ASSIGNMENT",
      title: "New assignment",
      body: `${user.name} assigned: ${record.title}`,
      taskId: record.id,
    },
  });
  const due = record.dueAt
    ? DateTime.fromJSDate(record.dueAt)
        .setZone(user.timeZone)
        .toFormat("ccc, d LLL yyyy, h:mm a ZZZZ")
    : record.dueDate;
  return {
    id: record.id,
    message: `Assigned to ${assignee.name}.${due ? ` Due ${due}.` : ""}`,
  };
}
export async function authorizedTask(
  user: User,
  id: string,
  tx: Prisma.TransactionClient = db,
) {
  const task = await tx.task.findFirst({
    where: { id, ...(user.role === "OWNER" ? {} : { assigneeId: user.id }) },
  });
  if (!task) throw new Error("Not found");
  return task;
}
export async function updateTask(user: User, id: string, input: unknown) {
  const data = z
    .object({
      status: z.enum(["TODO", "IN_PROGRESS", "READY_FOR_REVIEW", "DONE"]),
      deliveryLink: z
        .url()
        .refine((s) => /^https?:\/\//i.test(s), "Use an HTTP or HTTPS URL.")
        .optional(),
    })
    .parse(input);
  return db.$transaction(async (tx) => {
    await tx.$queryRaw`SELECT id FROM "Task" WHERE id=${id} FOR UPDATE`;
    const task = await authorizedTask(user, id, tx);
    const allowed =
      user.role === "OWNER"
        ? {
            TODO: ["IN_PROGRESS"],
            IN_PROGRESS: ["READY_FOR_REVIEW"],
            READY_FOR_REVIEW: ["DONE", "IN_PROGRESS"],
            DONE: ["IN_PROGRESS"],
          }
        : {
            TODO: ["IN_PROGRESS"],
            IN_PROGRESS: ["READY_FOR_REVIEW"],
            READY_FOR_REVIEW: [],
            DONE: [],
          };
    if (!allowed[task.status].includes(data.status))
      throw new Error("This status change is not allowed.");
    if (
      data.status === "READY_FOR_REVIEW" &&
      !(data.deliveryLink || task.deliveryLink)
    )
      throw new Error("Add a delivery link before submitting.");
    const changed = await tx.task.updateMany({
      where: { id, status: task.status },
      data: {
        status: data.status,
        deliveryLink: data.deliveryLink,
        completedAt: data.status === "DONE" ? new Date() : null,
      },
    });
    if (changed.count !== 1)
      throw new Error("Task changed. Refresh and try again.");
    if (["READY_FOR_REVIEW", "DONE"].includes(data.status))
      await tx.timeEntry.updateMany({
        where: { taskId: id, endedAt: null },
        data: { endedAt: new Date() },
      });
    const recipient =
      data.status === "READY_FOR_REVIEW" ? task.assignedById : task.assigneeId;
    if (recipient !== user.id)
      await tx.notification.create({
        data: {
          userId: recipient,
          kind: "TASK",
          title: "Task updated",
          body: `${task.title}: ${data.status.replaceAll("_", " ").toLowerCase()}`,
          taskId: id,
        },
      });
    return { message: "Task updated." };
  });
}
export async function dashboard(user: User, day: string) {
  const range = localDay(day, user.timeZone);
  const taskWhere = user.role === "OWNER" ? {} : { assigneeId: user.id };
  const [
    activities,
    completed,
    tasks,
    notes,
    reminders,
    projects,
    employees,
    imports,
    timeEntries,
    notifications,
    devices,
    desktopSamples,
    contacts,
  ] = await Promise.all([
    db.activity.findMany({
      where: { authorId: user.id, happenedAt: range },
      include: { project: true },
      orderBy: { happenedAt: "desc" },
    }),
    db.task.findMany({
      where: { ...taskWhere, completedAt: range },
      include: { assignee: { select: { name: true } } },
    }),
    db.task.findMany({
      where: taskWhere,
      include: {
        assignee: { select: { id: true, name: true } },
        project: true,
      },
      orderBy: [{ createdAt: "desc" }],
    }),
    db.note.findMany({
      where: { OR: [{ authorId: user.id }, { visibility: "TEAM" }] },
      include: { project: true },
      orderBy: { updatedAt: "desc" },
    }),
    db.reminder.findMany({
      where: { ownerId: user.id },
      orderBy: { scheduledAt: "asc" },
    }),
    db.project.findMany(),
    user.role === "OWNER"
      ? db.user.findMany({
          where: { role: "EMPLOYEE" },
          select: { id: true, name: true },
        })
      : [],
    user.role === "OWNER"
      ? db.incomingAssignment.findMany({
          where: { state: "UNMATCHED" },
          orderBy: { createdAt: "desc" },
        })
      : [],
    db.timeEntry.findMany({
      where: user.role === "OWNER" ? {} : { userId: user.id },
      include: { user: { select: { name: true } } },
      orderBy: { startedAt: "desc" },
    }),
    db.notification.findMany({
      where: { userId: user.id },
      orderBy: { createdAt: "desc" },
      take: 100,
    }),
    db.desktopDevice.findMany({
      where: { userId: user.id },
      select: { id: true, name: true, lastSeenAt: true, revokedAt: true },
    }),
    db.desktopSample.findMany({
      where: { device: { userId: user.id }, startedAt: range },
      orderBy: { startedAt: "asc" },
      take: 10000,
    }),
    db.user.findMany({ select: { id: true, name: true } }),
  ]);
  return {
    user: {
      id: user.id,
      name: user.name,
      role: user.role,
      timeZone: user.timeZone,
    },
    day,
    today: DateTime.now().setZone(user.timeZone).toISODate()!,
    serverNow: new Date().toISOString(),
    activities,
    completed,
    tasks,
    notes,
    reminders,
    projects,
    employees,
    imports,
    timeEntries,
    notifications,
    devices,
    desktopSamples,
    contacts,
    mock: {
      assistant: process.env.ASSISTANT_PROVIDER !== "openai",
      speech: process.env.STT_PROVIDER !== "openai" || !process.env.STT_API_KEY,
      email: process.env.EMAIL_PROVIDER !== "resend",
    },
  };
}
export async function changeNoteVisibility(
  user: User,
  id: string,
  visibility: unknown,
) {
  const value = z.enum(["PRIVATE", "TEAM"]).parse(visibility);
  const note = await db.note.updateMany({
    where: { id, authorId: user.id },
    data: { visibility: value },
  });
  if (!note.count) throw new Error("Not found");
  return { message: "Sharing updated." };
}
