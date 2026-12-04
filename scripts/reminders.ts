import "dotenv/config";
import { dispatchReminders } from "../src/lib/reminders";
import { db } from "../src/lib/db";
async function main() {
  const watch = process.argv.includes("--watch");
  if (watch)
    console.log(
      "Reminder worker active: checking every 15 seconds. Ctrl+C to stop.",
    );
  do {
    try {
      const result = await dispatchReminders();
      if (!watch || result.claimed) console.log(result);
    } catch (error) {
      console.error(error);
      if (!watch) throw error;
    }
    if (watch) await new Promise((resolve) => setTimeout(resolve, 15000));
  } while (watch);
}
main()
  .catch(() => {
    process.exitCode = 1;
  })
  .finally(() => db.$disconnect());
