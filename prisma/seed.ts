import "dotenv/config";
import { hash } from "bcryptjs";
import { DateTime } from "luxon";
import { db } from "../src/lib/db";
async function main() {
  if (process.env.DEMO_MODE !== "true")
    throw new Error(
      "Seed requires DEMO_MODE=true. Never run against production.",
    );
  const passwordHash = await hash("DemoStudio!2026", 12);
  for (const [id, name, email, role] of [
    ["demo-owner", "Arjun", "owner@demo.local", "OWNER"],
    ["demo-barani", "Barani", "barani@demo.local", "EMPLOYEE"],
    ["demo-meera", "Meera", "meera@demo.local", "EMPLOYEE"],
  ] as const)
    await db.user.upsert({
      where: { id },
      create: { id, name, email, role, passwordHash },
      update: {},
    });
  await db.project.upsert({
    where: { id: "gandhari" },
    create: {
      id: "gandhari",
      name: "Gandhari",
      description: "Film campaign · edit, sound & social",
    },
    update: {},
  });
  const now = DateTime.now().setZone("Asia/Kolkata");
  for (const [id, description, happenedAt, category] of [
    [
      "demo-activity",
      "Reviewed the Gandhari first cut",
      now.set({ hour: 9, minute: 30 }),
      "WORK",
    ],
    [
      "demo-walk",
      "Morning walk and a little space to think",
      now.set({ hour: 7, minute: 15 }),
      "PERSONAL",
    ],
    [
      "demo-yesterday",
      "Discussed the Gandhari launch with the team",
      now.minus({ days: 1 }).set({ hour: 16 }),
      "WORK",
    ],
  ] as const)
    await db.activity.upsert({
      where: { id },
      create: {
        id,
        authorId: "demo-owner",
        description,
        happenedAt: happenedAt.toJSDate(),
        category,
        projectId: category === "WORK" ? "gandhari" : null,
      },
      update: {},
    });
  await db.task.upsert({
    where: { id: "demo-review" },
    create: {
      id: "demo-review",
      title: "Gandhari · teaser first cut",
      description: "Review pacing, sound design and the end card.",
      assigneeId: "demo-barani",
      assignedById: "demo-owner",
      projectId: "gandhari",
      status: "READY_FOR_REVIEW",
      deliveryLink: "https://example.com/demo-delivery",
      dueDate: now.toISODate(),
    },
    update: {},
  });
  await db.task.upsert({
    where: { id: "demo-poster" },
    create: {
      id: "demo-poster",
      title: "Explore the poster direction",
      assigneeId: "demo-meera",
      assignedById: "demo-owner",
      projectId: "gandhari",
      dueDate: now.plus({ days: 1 }).toISODate(),
    },
    update: {},
  });
  await db.note.upsert({
    where: { id: "demo-note" },
    create: {
      id: "demo-note",
      authorId: "demo-owner",
      title: "A quieter opening",
      body: "Open with the dialogue before the title card. Let the scene breathe.",
      projectId: "gandhari",
    },
    update: {},
  });
  await db.whatsAppIdentity.upsert({
    where: {
      provider_accountId_externalId: {
        provider: "sample",
        accountId: "local",
        externalId: "demo-barani-identity",
      },
    },
    create: {
      provider: "sample",
      accountId: "local",
      externalId: "demo-barani-identity",
      userId: "demo-barani",
    },
    update: {},
  });
  console.log(
    "Demo ready. owner@demo.local / barani@demo.local / meera@demo.local — password: DemoStudio!2026",
  );
}
main().finally(() => db.$disconnect());
