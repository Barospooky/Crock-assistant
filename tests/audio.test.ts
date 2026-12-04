import { test } from "node:test";
import assert from "node:assert/strict";
import { inspectAudio } from "../src/lib/audio";
function wav(seconds: number) {
  const rate = 8000;
  const size = seconds * rate * 2;
  const b = Buffer.alloc(44 + size);
  b.write("RIFF");
  b.writeUInt32LE(size + 36, 4);
  b.write("WAVEfmt ", 8);
  b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22);
  b.writeUInt32LE(rate, 24);
  b.writeUInt32LE(rate * 2, 28);
  b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34);
  b.write("data", 36);
  b.writeUInt32LE(size, 40);
  return b;
}
test("audio duration is measured on the server, not trusted from client metadata", async () => {
  assert(Math.abs((await inspectAudio(wav(1))) - 1) < 0.1);
  await assert.rejects(() => inspectAudio(wav(61)), /60 seconds/);
  await assert.rejects(
    () => inspectAudio(Buffer.from("not audio")),
    /Cannot read/,
  );
});
