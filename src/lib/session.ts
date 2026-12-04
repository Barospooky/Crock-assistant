import { auth } from "@/auth";
import { db } from "./db";
export async function actingUser() {
  const session = await auth();
  if (!session?.user?.id) throw new Error("Unauthenticated");
  const user = await db.user.findUnique({ where: { id: session.user.id } });
  if (!user) throw new Error("Unauthenticated");
  return user;
}
