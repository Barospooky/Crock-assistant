CREATE UNIQUE INDEX "TimeEntry_one_running_per_user" ON "TimeEntry" ("userId") WHERE "endedAt" IS NULL;
ALTER TABLE "TimeEntry" ADD CONSTRAINT "TimeEntry_valid_interval" CHECK ("endedAt" IS NULL OR "endedAt" > "startedAt");
ALTER TABLE "DesktopSample" ADD CONSTRAINT "DesktopSample_valid_interval" CHECK ("endedAt" > "startedAt");
