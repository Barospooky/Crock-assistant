import { spawn } from "node:child_process";
import ffprobe from "ffprobe-static";
export async function inspectAudio(buffer: Buffer) {
  const output = await new Promise<string>((resolve, reject) => {
    const process = spawn(
      ffprobe.path,
      [
        "-v",
        "error",
        "-protocol_whitelist",
        "pipe",
        "-i",
        "pipe:0",
        "-select_streams",
        "a:0",
        "-show_entries",
        "packet=pts_time,duration_time",
        "-of",
        "json",
      ],
      { windowsHide: true, stdio: ["pipe", "pipe", "pipe"] },
    );
    const chunks: Buffer[] = [];
    let size = 0;
    const timeout = setTimeout(() => {
      process.kill();
      reject(new Error("Audio inspection timed out. Use a shorter clip."));
    }, 15000);
    process.stdout.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size > 4_000_000) {
        process.kill();
        reject(new Error("Audio exceeds the inspection limit."));
      } else chunks.push(chunk);
    });
    process.stderr.resume();
    process.stdin.on("error", () => {});
    process.on("error", (error) => {
      clearTimeout(timeout);
      reject(error);
    });
    process.on("close", (code) => {
      clearTimeout(timeout);
      if (code !== 0)
        reject(new Error("Cannot read this recording. Please use text input."));
      else resolve(Buffer.concat(chunks).toString());
    });
    process.stdin.end(buffer);
  });
  const packets =
    (
      JSON.parse(output) as {
        packets?: { pts_time?: string; duration_time?: string }[];
      }
    ).packets || [];
  const timed = packets.filter((p) => Number.isFinite(Number(p.pts_time)));
  if (!timed.length)
    throw new Error(
      "Could not measure recording duration. Please use text input.",
    );
  const first = Math.min(...timed.map((p) => Number(p.pts_time)));
  const last = Math.max(
    ...timed.map((p) => Number(p.pts_time) + Number(p.duration_time || 0)),
  );
  const duration = last - first;
  if (duration <= 0 || duration > 60)
    throw new Error("Record a clip up to 60 seconds.");
  return duration;
}
