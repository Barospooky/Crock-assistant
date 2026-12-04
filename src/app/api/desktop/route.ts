import { ingestDesktop } from "@/lib/desktop";
import { readBounded } from "@/lib/request";
export async function POST(request: Request) {
  try {
    const token = request.headers.get("authorization")?.replace(/^Bearer /, "");
    if (!token) throw new Error("Unauthenticated");
    const body = JSON.parse((await readBounded(request, 64000)).toString());
    return Response.json(await ingestDesktop(token, body.samples));
  } catch (error) {
    const message = error instanceof Error ? error.message : "Upload failed";
    return Response.json(
      { error: message },
      { status: message === "Unauthenticated" ? 401 : 400 },
    );
  }
}
