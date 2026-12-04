import "dotenv/config";
import { db } from "../src/lib/db";
async function main() {
  console.log({ appUtc: new Date().toISOString() });
  console.log(
    await db.$queryRaw`SELECT NOW()::text AS database_now, (NOW() AT TIME ZONE 'UTC')::text AS database_utc, current_setting('TimeZone') AS timezone`,
  );
  console.log(
    await db.reminder.findMany({
      where: { message: "send feedback to the editing team" },
      select: {
        scheduledAt: true,
        nextAttemptAt: true,
        createdAt: true,
        deliveredAt: true,
      },
      orderBy: { createdAt: "desc" },
      take: 2,
    }),
  );
}
main().finally(() => db.$disconnect());
