"use client";
import { useEffect, useState } from "react";
import { DateTime } from "luxon";
type Entry = {
  id: string;
  userId: string;
  taskId: string;
  startedAt: string;
  endedAt: string | null;
  source: string;
  note: string;
  user: { name: string };
};
type Sample = {
  id: string;
  deviceId: string;
  appName: string;
  idle: boolean;
  startedAt: string;
  endedAt: string;
  timeEntryId: string | null;
};
type Task = {
  id: string;
  title: string;
  status: string;
  assignee: { id: string; name: string };
};
type Device = {
  id: string;
  name: string;
  lastSeenAt: string | null;
  revokedAt: string | null;
};
export default function WorkProgress({
  userId,
  zone,
  day,
  serverNow,
  tasks,
  entries,
  devices,
  samples,
  busy,
  onAction,
}: {
  userId: string;
  zone: string;
  day: string;
  serverNow: string;
  tasks: Task[];
  entries: Entry[];
  devices: Device[];
  samples: Sample[];
  busy: boolean;
  onAction: (body: unknown) => Promise<boolean>;
}) {
  const [now, setNow] = useState(() => Date.parse(serverNow));
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [edit, setEdit] = useState<Entry | null>(null);
  useEffect(() => {
    const anchor = performance.now();
    const t = setInterval(
      () => setNow(Date.parse(serverNow) + performance.now() - anchor),
      1000,
    );
    return () => clearInterval(t);
  }, [serverNow]);
  const start = DateTime.fromISO(day, { zone }).startOf("day").toMillis(),
    end = DateTime.fromMillis(start, { zone }).plus({ days: 1 }).toMillis();
  const seconds = (entry: Entry) =>
    Math.max(
      0,
      (Math.min(entry.endedAt ? Date.parse(entry.endedAt) : now, end, now) -
        Math.max(Date.parse(entry.startedAt), start)) /
        1000,
    );
  const hours = tasks.map((task) => ({
    task,
    seconds: entries
      .filter((e) => e.taskId === task.id)
      .reduce((sum, e) => sum + seconds(e), 0),
  }));
  const maximum = Math.max(3600, ...hours.map((h) => h.seconds));
  const own = tasks.filter((t) => t.assignee.id === userId);
  const groups = Object.values(
    samples.reduce<
      Record<
        string,
        { name: string; idle: boolean; seconds: number; pending: string[] }
      >
    >((acc, s) => {
      const key = s.deviceId + s.appName + s.idle;
      const g = (acc[key] ??= {
        name: s.appName,
        idle: s.idle,
        seconds: 0,
        pending: [],
      });
      g.seconds += (Date.parse(s.endedAt) - Date.parse(s.startedAt)) / 1000;
      if (!s.idle && !s.timeEntryId) g.pending.push(s.id);
      return acc;
    }, {}),
  );
  const local = (s: string) =>
    DateTime.fromISO(s).setZone(zone).toFormat("yyyy-MM-dd'T'HH:mm:ss");
  const labels: Record<string, string> = {
    TODO: "To do",
    IN_PROGRESS: "In progress",
    READY_FOR_REVIEW: "Ready for review",
    DONE: "Done",
  };
  return (
    <section className="progress-view">
      <section className="panel">
        <h2>Work progress</h2>
        <p className="section-subtitle">
          {day} · {zone}. Recorded time is not a measure of productivity.
          Desktop time appears here only after employee review.
        </p>
        <div className="progress-summary">
          <strong>
            {(hours.reduce((s, h) => s + h.seconds, 0) / 3600).toFixed(2)} hours
            reported
          </strong>
          <span>
            {tasks.filter((t) => t.status === "DONE").length} of {tasks.length}{" "}
            tasks done · current status, all dates
          </span>
        </div>
        <div className="hours-chart" aria-label="Reported hours per task">
          {hours.map(({ task, seconds }) => (
            <div className="hours-row" key={task.id}>
              <div>
                <strong>{task.title}</strong>
                <small>
                  {task.assignee.name} · {labels[task.status]}
                </small>
              </div>
              <div className="bar-track">
                <span style={{ width: `${(seconds / maximum) * 100}%` }} />
              </div>
              <output>{(seconds / 3600).toFixed(2)} h</output>
            </div>
          ))}
          {!tasks.length && <p>No assigned tasks yet.</p>}
        </div>
        <div className="status-chart" aria-label="Current task status counts">
          {Object.entries(labels).map(([status, label]) => {
            const count = tasks.filter((t) => t.status === status).length;
            return (
              <div key={status}>
                <span>
                  {label}: {count}
                </span>
                <div className="bar-track">
                  <span
                    style={{
                      width: `${(count / Math.max(1, tasks.length)) * 100}%`,
                    }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </section>
      <section className="panel">
        <h2>Your laptop companion</h2>
        <p className="section-subtitle">
          Windows and macOS · application names and active/idle time only. No
          window titles, files, screenshots, browsing URLs, or keystrokes. You
          control when collection runs.
        </p>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <form
          className="inline-form"
          onSubmit={async (e) => {
            e.preventDefault();
            setError("");
            const f = new FormData(e.currentTarget);
            try {
              const r = await fetch("/api/app", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  kind: "pair-device",
                  name: f.get("name"),
                }),
              });
              const result = await r.json();
              if (!r.ok) throw new Error(result.error);
              setToken(result.token);
            } catch (err) {
              setError(err instanceof Error ? err.message : "Pairing failed");
            }
          }}
        >
          <label>
            Device name
            <input
              name="name"
              required
              maxLength={80}
              placeholder="My editing laptop"
            />
          </label>
          <button disabled={busy}>Pair a device</button>
        </form>
        {token && (
          <div className="device-token">
            <strong>Copy this token now; it is shown only once.</strong>
            <input readOnly aria-label="Device token" value={token} />
            <p>
              Run{" "}
              <code>
                python desktop/companion.py --server http://localhost:3000
              </code>{" "}
              on this computer, then paste the token at the hidden prompt. Other
              laptops need your deployed HTTPS app URL and their own signed-in
              account.
            </p>
            <button onClick={() => setToken("")}>Hide token</button>
          </div>
        )}
        {devices.map((d) => (
          <div className="device-row" key={d.id}>
            <span>
              {d.name} ·{" "}
              {d.revokedAt
                ? "Revoked"
                : d.lastSeenAt
                  ? `Last seen ${DateTime.fromISO(d.lastSeenAt).setZone(zone).toFormat("d LLL h:mm a")}`
                  : "Awaiting first sample"}
            </span>
            {!d.revokedAt && (
              <button
                onClick={() => onAction({ kind: "revoke-device", id: d.id })}
              >
                Revoke access
              </button>
            )}
          </div>
        ))}
        <h3>Review application time · {day}</h3>
        <p className="section-subtitle">
          Sampling is approximate. Idle time is never assigned as work.
          Application names alone cannot identify a task: choose the correct
          task before submitting.
        </p>
        {groups.map((g, i) => (
          <div className="sample-group" key={i}>
            <strong>{g.name}</strong>
            <span>
              {g.idle ? "Idle" : "Active"} · {(g.seconds / 60).toFixed(1)} min
            </span>
            {g.pending.length > 0 && own.length > 0 && (
              <form
                className="inline-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  const f = new FormData(e.currentTarget);
                  void onAction({
                    kind: "attribute-desktop",
                    taskId: f.get("taskId"),
                    sampleIds: g.pending.slice(0, 500),
                  });
                }}
              >
                <select
                  name="taskId"
                  aria-label={`Task for ${g.name}`}
                  required
                >
                  {own.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.title}
                    </option>
                  ))}
                </select>
                <button disabled={busy}>
                  Review & submit {Math.min(g.pending.length, 500)} intervals
                </button>
              </form>
            )}
          </div>
        ))}
        {!groups.length && (
          <p className="muted">
            No desktop samples on this day. Start the companion on your own
            laptop to collect them.
          </p>
        )}
      </section>
      <section className="panel">
        <h2>Manual time and corrections</h2>
        <p className="section-subtitle">
          Use this when a timer was missed. Overlapping intervals are rejected
          to avoid counting the same time twice.
        </p>
        {own.length > 0 && (
          <form
            key={edit?.id || "new"}
            className="time-form"
            onSubmit={async (e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              if (
                await onAction({
                  kind: "time",
                  operation: "save",
                  entryId: edit?.id,
                  taskId: f.get("taskId"),
                  startedAt: f.get("start"),
                  endedAt: f.get("end"),
                  note: f.get("note"),
                })
              )
                setEdit(null);
            }}
          >
            <label>
              Task
              <select name="taskId" defaultValue={edit?.taskId} required>
                {own.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Started
              <input
                name="start"
                type="datetime-local"
                step="1"
                defaultValue={edit ? local(edit.startedAt) : ""}
                required
              />
            </label>
            <label>
              Ended
              <input
                name="end"
                type="datetime-local"
                step="1"
                defaultValue={edit?.endedAt ? local(edit.endedAt) : ""}
                required
              />
            </label>
            <label>
              Note
              <input
                name="note"
                maxLength={500}
                defaultValue={edit?.note || ""}
              />
            </label>
            <button disabled={busy}>
              {edit ? "Save correction" : "Log time"}
            </button>
            {edit && (
              <button type="button" onClick={() => setEdit(null)}>
                Cancel correction
              </button>
            )}
          </form>
        )}
        {entries
          .filter((e) => seconds(e) > 0)
          .slice(0, 30)
          .map((e) => (
            <div className="device-row" key={e.id}>
              <span>
                {tasks.find((t) => t.id === e.taskId)?.title} · {e.user.name} ·{" "}
                {(seconds(e) / 60).toFixed(1)} min ·{" "}
                {e.source === "DESKTOP_REVIEWED"
                  ? "Desktop, reviewed"
                  : e.source === "TIMER"
                    ? "Timer"
                    : "Manual"}
                {!e.endedAt ? " · running" : ""}
              </span>
              {e.userId === userId &&
                (e.endedAt ? (
                  <button onClick={() => setEdit(e)}>Correct entry</button>
                ) : (
                  <button
                    onClick={() =>
                      onAction({
                        kind: "time",
                        operation: "stop",
                        entryId: e.id,
                      })
                    }
                  >
                    Stop timer
                  </button>
                ))}
            </div>
          ))}
      </section>
    </section>
  );
}
