import "dotenv/config";
import EmbeddedPostgres from "embedded-postgres";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
async function main() {
  const databaseDir = resolve(".postgres");
  const pg = new EmbeddedPostgres({
    databaseDir,
    user: "postgres",
    password: "local_demo_only",
    port: 54329,
    persistent: true,
    postgresFlags: ["-h", "127.0.0.1"],
    onLog: (message) => console.log(String(message).trimEnd()),
    onError: (message) => {
      if (String(message).includes("FATAL")) console.error(message);
    },
  });
  if (!existsSync(resolve(databaseDir, "PG_VERSION"))) await pg.initialise();
  await pg.start();
  const client = pg.getPgClient();
  await client.connect();
  const result = await client.query(
    "SELECT 1 FROM pg_database WHERE datname='daily_assistant'",
  );
  await client.end();
  if (!result.rows.length) await pg.createDatabase("daily_assistant");
  console.log(
    "Local PostgreSQL ready on 127.0.0.1:54329. Data persists in .postgres/. Ctrl+C to stop.",
  );
  const stop = async () => {
    await pg.stop();
    process.exit(0);
  };
  process.on("SIGINT", stop);
  process.on("SIGTERM", stop);
  setInterval(() => {}, 60000);
}
main().catch((e) => {
  console.error(
    e ?? "PostgreSQL exited before it was ready. See the database log above.",
  );
  process.exitCode = 1;
});
