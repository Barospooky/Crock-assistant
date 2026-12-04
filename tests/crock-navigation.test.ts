import assert from "node:assert/strict";
import test from "node:test";
import { crockNavigation } from "../src/lib/crock-navigation";

test("Crock opens local today and explicit history dates", () => {
  for (const command of ["Hey Crock, show my dashboard", "Crock what did I do today?", "I want to see what I did today"])
    assert.deepEqual(crockNavigation(command, "2026-12-04"), { day: "2026-12-04" });
  assert.deepEqual(crockNavigation("Crock show what I did on November 30", "2026-12-04"), { day: "2026-11-30" });
  assert.deepEqual(crockNavigation("Open my dashboard for Nov 30, 2025", "2026-12-04"), { day: "2025-11-30" });
  assert.deepEqual(crockNavigation("Show my activity yesterday", "2026-01-01"), { day: "2025-12-31" });
});

test("Crock rejects invalid dates and leaves action requests to confirmation", () => {
  assert.ok(crockNavigation("Show my dashboard on February 30", "2026-12-04")?.hasOwnProperty("error"));
  assert.equal(crockNavigation("Show my dashboard and assign a task to Barani", "2026-12-04"), null);
  assert.equal(crockNavigation("Remind me in five minutes", "2026-12-04"), null);
});
