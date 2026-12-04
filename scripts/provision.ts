import "dotenv/config";
import { hash } from "bcryptjs";
import { db } from "../src/lib/db";
async function main() {
  const [name, email] = process.argv.slice(2);
  const password = process.env.PROVISION_PASSWORD;
  if (!name || !email || !password || password.length < 12)
    throw new Error(
      'Usage: set PROVISION_PASSWORD (12+ characters), then npm run provision -- "Name" "email". Employees only.',
    );
  await db.user.create({
    data: {
      name,
      email: email.toLowerCase(),
      passwordHash: await hash(password, 12),
      role: "EMPLOYEE",
    },
  });
  console.log("Employee provisioned.");
}
main().finally(() => db.$disconnect());
