import { PrismaClient } from "@prisma/client";
const globalDb = globalThis as unknown as { prisma?: PrismaClient };
export const db =
  globalDb.prisma ??
  new PrismaClient({
    // Windows local PostgreSQL connections can take over two seconds to warm up.
    transactionOptions: { maxWait: 10000, timeout: 15000 },
  });
if (process.env.NODE_ENV !== "production") globalDb.prisma = db;
