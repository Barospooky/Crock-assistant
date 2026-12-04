import { NextRequest, NextResponse } from "next/server";
import { DateTime } from "luxon";
import { actingUser } from "@/lib/session";
import {
  authorizedTask,
  changeNoteVisibility,
  dashboard,
  ownerOnly,
  perform,
  updateTask,
} from "@/lib/actions";
import { confirm, propose } from "@/lib/assistant";
import { db } from "@/lib/db";
import { handleAssignment } from "@/lib/whatsapp";
import { checkOrigin, readBounded } from "@/lib/request";
import { trackTime } from "@/lib/time-tracking";
import { pairDevice, revokeDevice, attributeDesktop } from "@/lib/desktop";
function failure(error: unknown) {
  const message = error instanceof Error ? error.message : "Request failed";
  const status =
    message === "Unauthenticated"
      ? 401
      : message === "Forbidden"
        ? 403
        : message === "Not found"
          ? 404
          : 400;
  return NextResponse.json(
    {
      error: message.startsWith("[")
        ? "Check the form fields and try again."
        : message,
    },
    { status },
  );
}
export async function GET(request: NextRequest) {
  try {
    const user = await actingUser();
    const query = request.nextUrl.searchParams;
    if (query.get("task"))
      return NextResponse.json(await authorizedTask(user, query.get("task")!));
    if (query.get("note")) {
      const note = await db.note.findFirst({
        where: {
          id: query.get("note")!,
          OR: [{ authorId: user.id }, { visibility: "TEAM" }],
        },
      });
      if (!note) throw new Error("Not found");
      return NextResponse.json(note);
    }
    return NextResponse.json(
      await dashboard(
        user,
        query.get("day") || DateTime.now().setZone(user.timeZone).toISODate()!,
      ),
    );
  } catch (error) {
    return failure(error);
  }
}
export async function POST(request: NextRequest) {
  try {
    checkOrigin(request);
    if (Number(request.headers.get("content-length") || 0) > 20000)
      throw new Error("Request too large.");
    const user = await actingUser();
    const body = JSON.parse((await readBounded(request, 20000)).toString());
    if (body.kind === "pair-device")
      return NextResponse.json(await pairDevice(user, body.name));
    if (body.kind === "revoke-device")
      return NextResponse.json(await revokeDevice(user, String(body.id)));
    if (body.kind === "attribute-desktop")
      return NextResponse.json(await attributeDesktop(user, body));
    if (body.kind === "time")
      return NextResponse.json(await trackTime(user, body));
    if (body.kind === "read-notification") {
      const changed = await db.notification.updateMany({
        where: { id: String(body.id), userId: user.id },
        data: { readAt: new Date() },
      });
      if (!changed.count) throw new Error("Not found");
      return NextResponse.json({ message: "Notification read." });
    }
    if (body.kind === "manual")
      return NextResponse.json(await perform(user, body.action));
    if (body.kind === "task")
      return NextResponse.json(await updateTask(user, String(body.id), body));
    if (body.kind === "sharing")
      return NextResponse.json(
        await changeNoteVisibility(user, String(body.id), body.visibility),
      );
    if (body.kind === "propose")
      return NextResponse.json(await propose(user, body.text));
    if (body.kind === "confirm")
      return NextResponse.json(
        await confirm(user, String(body.id), body.actions ?? body.action),
      );
    if (body.kind === "whatsapp-sample") {
      ownerOnly(user);
      if (process.env.DEMO_MODE !== "true")
        throw new Error("Sample events are disabled.");
      return NextResponse.json(
        await handleAssignment({
          ...body.event,
          provider: "sample",
          accountId: "local",
        }),
      );
    }
    throw new Error("Unknown action.");
  } catch (error) {
    return failure(error);
  }
}
