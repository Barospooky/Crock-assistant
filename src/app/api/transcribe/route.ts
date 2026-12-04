import { actingUser } from "@/lib/session";
import { checkOrigin, readBounded } from "@/lib/request";
import { inspectAudio } from "@/lib/audio";
export async function POST(request: Request) {
  try {
    await actingUser();
    checkOrigin(request);
    if (process.env.STT_PROVIDER !== "openai" || !process.env.STT_API_KEY)
      return Response.json(
        {
          error:
            "Server speech recognition is not configured. Use browser voice where available or type your message. No sample transcript has been substituted.",
        },
        { status: 503 },
      );
    if (Number(request.headers.get("content-length") || 0) > 5_500_000)
      return Response.json(
        { error: "Clip is too large (5 MB maximum)." },
        { status: 413 },
      );
    const bytes = await readBounded(request, 5_500_000);
    const form = await new Response(bytes, {
      headers: { "Content-Type": request.headers.get("content-type") || "" },
    }).formData();
    const file = form.get("audio");
    const duration = Number(form.get("duration"));
    if (
      !(file instanceof File) ||
      !file.size ||
      file.size > 5_000_000 ||
      !Number.isFinite(duration) ||
      duration <= 0 ||
      duration > 60
    )
      throw new Error("Record a clip up to 60 seconds and 5 MB.");
    if (
      !["audio/webm", "audio/mp4", "audio/ogg", "audio/wav"].some((t) =>
        file.type.startsWith(t),
      )
    )
      throw new Error("Unsupported recording format. Please use text input.");
    await inspectAudio(Buffer.from(await file.arrayBuffer()));
    if (!process.env.STT_API_KEY)
      throw new Error("Speech provider is not configured. Use text input.");
    const upload = new FormData();
    upload.set("file", file);
    upload.set("model", process.env.STT_MODEL || "whisper-1");
    const language = String(form.get("language") || "auto");
    if (!["auto", "en", "hi", "ta"].includes(language))
      throw new Error(
        "Choose English, Hindi, Tamil, or automatic language detection.",
      );
    if (language !== "auto") upload.set("language", language);
    const response = await fetch(
      `${process.env.STT_BASE_URL || "https://api.openai.com/v1"}/audio/transcriptions`,
      {
        method: "POST",
        headers: { Authorization: `Bearer ${process.env.STT_API_KEY}` },
        body: upload,
        signal: AbortSignal.timeout(60000),
      },
    );
    if (!response.ok)
      throw new Error("Transcription failed. Please use text input.");
    const result = await response.json();
    return Response.json({ text: result.text, mock: false });
  } catch (error) {
    return Response.json(
      {
        error: error instanceof Error ? error.message : "Transcription failed",
      },
      { status: 400 },
    );
  }
}
