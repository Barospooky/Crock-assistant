"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { signOut } from "next-auth/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { DateTime } from "luxon";
import {
  Activity,
  AudioLines,
  Bell,
  CalendarDays,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  ExternalLink,
  FileText,
  LayoutDashboard,
  LoaderCircle,
  LogOut,
  Mic,
  Plus,
  Search,
  Send,
  Sparkles,
  Square,
  Users,
  X,
} from "lucide-react";
import type { dashboard } from "@/lib/actions";
import type { Action } from "@/lib/actions";
import BatchPreview from "./batch-preview";
import WorkProgress from "./work-progress";
import { browserRecognition, type Recognition } from "@/lib/browser-speech";
import { crockNavigation } from "@/lib/crock-navigation";
type Data = JSONify<Awaited<ReturnType<typeof dashboard>>>;
type JSONify<T> = T extends Date
  ? string
  : T extends Array<infer U>
    ? JSONify<U>[]
    : T extends object
      ? { [K in keyof T]: JSONify<T[K]> }
      : T;
type Task = Data["tasks"][number];
type Preview = {
  id: string;
  action: Action;
  actions?: Action[];
  employeeName?: string;
  projectName?: string;
};
type Summary = {
  day: string;
  activities: Data["activities"];
  completed: Data["completed"];
  pending: Task[];
  reminders: Data["reminders"];
  delegated: Task[];
  workTime: {
    taskId: string;
    title: string;
    person: string;
    seconds: number;
  }[];
};
const labels = {
  TODO: "To do",
  IN_PROGRESS: "In progress",
  READY_FOR_REVIEW: "Ready for review",
  DONE: "Done",
};
const actionLabels = {
  send_message: "Send an in-app message",
  log_activity: "Log an activity",
  save_note: "Save a note",
  create_reminder: "Create a reminder",
  assign_task: "Assign a task",
};
async function api(body: unknown) {
  const response = await fetch("/api/app", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}
export default function Workspace() {
  const router = useRouter();
  const [data, setData] = useState<Data | null>(null);
  const [day, setDay] = useState("");
  const [tab, setTab] = useState("today");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [relatedTask, setRelatedTask] = useState<{
    id: string;
    title: string;
  } | null>(null);
  const [modal, setModal] = useState<Action["action"] | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [project, setProject] = useState("");
  const [query, setQuery] = useState("");
  const [recording, setRecording] = useState(false);
  const [language, setLanguage] = useState("en");
  const speech = useRef<Recognition | null>(null);
  const latestRequest = useRef(0);
  const recorder = useRef<MediaRecorder | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const load = useCallback(async () => {
    const requestNumber = ++latestRequest.current;
    setLoading(true);
    try {
      const response = await fetch(`/api/app${day ? `?day=${day}` : ""}`);
      if (response.status === 401) {
        router.replace("/login");
        return;
      }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      if (requestNumber === latestRequest.current) setData(result);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load workspace.");
    } finally {
      setLoading(false);
    }
  }, [day, router]);
  // This effect loads remote state when the selected day changes.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === "visible") void load();
    };
    const timer = setInterval(refresh, 10000);
    window.addEventListener("focus", refresh);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [load]);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      speech.current?.abort();
      if (recorder.current?.state === "recording") recorder.current.stop();
      recorder.current?.stream.getTracks().forEach((t) => t.stop());
    },
    [],
  );
  async function run(
    body: unknown,
    onSuccess?: (r: Record<string, unknown>) => void,
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const r = await api(body);
      if (r.message) setNotice(r.message);
      if (r.relatedTask) setRelatedTask(r.relatedTask);
      onSuccess?.(r);
      await load();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed.");
      return false;
    } finally {
      setBusy(false);
    }
  }
  function openRequestedScreen(command: string) {
    if (!data) return false;
    const navigation = crockNavigation(command, data.today);
    if (!navigation) return false;
    if ("error" in navigation) {
      setError(navigation.error);
      return true;
    }
    setError("");
    setSummary(null);
    setPreview(null);
    setModal(null);
    setProject("");
    setQuery("");
    setTab("today");
    setDay(navigation.day === data.today ? "" : navigation.day);
    setNotice(`Crock: Showing your dashboard for ${DateTime.fromISO(navigation.day).toFormat("d MMMM yyyy")}.`);
    return true;
  }
  async function ask() {
    if (!text.trim()) return;
    if (openRequestedScreen(text)) return;
    await run({ kind: "propose", text }, (r) => {
      if (r.proposal) setPreview(r.proposal as Preview);
      if (r.summary) setSummary(r.summary as Summary);
      if (r.clarification)
        setNotice(
          `${r.clarification}${Array.isArray(r.choices) ? ` ${r.choices.join(" · ")}` : ""}`,
        );
    });
  }
  async function microphone() {
    if (recording) {
      speech.current?.stop();
      recorder.current?.stop();
      return;
    }
    if (data?.mock.speech) {
      const recognition = browserRecognition();
      if (!recognition) {
        setError(
          "This browser has no speech recognition service. Type your message or configure server transcription. No sample transcript will be inserted.",
        );
        return;
      }
      speech.current = recognition;
      recognition.lang =
        language === "ta" ? "ta-IN" : language === "hi" ? "hi-IN" : "en-IN";
      recognition.continuous = false;
      recognition.interimResults = false;
      recognition.onresult = (event) => {
        const transcript = Array.from(event.results)
          .map((result) => result[0].transcript)
          .join(" ")
          .trim();
        if (transcript) {
          setText(transcript);
          if (openRequestedScreen(transcript)) return;
          setNotice(
            "Browser transcript ready. Check names and dates before previewing.",
          );
        }
      };
      recognition.onerror = (event) => {
        setError(
          `Browser voice failed (${event.error}). Check microphone permission or use text. For reliable multilingual voice, configure server transcription.`,
        );
        setRecording(false);
      };
      recognition.onend = () => {
        setRecording(false);
        if (timer.current) clearTimeout(timer.current);
        speech.current = null;
      };
      try {
        recognition.start();
        setRecording(true);
        setError("");
        setNotice(
          "Browser voice is listening. Your browser may send audio to its speech service.",
        );
        timer.current = setTimeout(() => recognition.stop(), 59000);
      } catch {
        setError("Browser speech could not start. Type your message instead.");
      }
      return;
    }
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setError(
        "Recording is unavailable here. Type your activity below. On a phone, microphone access requires HTTPS.",
      );
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = [
        "audio/webm;codecs=opus",
        "audio/mp4",
        "audio/ogg;codecs=opus",
      ].find((t) => MediaRecorder.isTypeSupported(t));
      if (!mime) {
        stream.getTracks().forEach((t) => t.stop());
        throw new Error(
          "No supported recording format. Please use text input.",
        );
      }
      const rec = new MediaRecorder(stream, { mimeType: mime });
      recorder.current = rec;
      const chunks: BlobPart[] = [];
      const start = Date.now();
      rec.ondataavailable = (e) => {
        if (e.data.size) chunks.push(e.data);
      };
      rec.onstop = async () => {
        if (timer.current) clearTimeout(timer.current);
        stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        setBusy(true);
        try {
          const blob = new Blob(chunks, { type: mime });
          if (blob.size > 5_000_000)
            throw new Error(
              "Clip is too large. Please record a shorter message.",
            );
          const form = new FormData();
          form.set("language", language);
          form.set(
            "audio",
            blob,
            mime.includes("mp4") ? "capture.mp4" : "capture.webm",
          );
          form.set(
            "duration",
            String(Math.min(60, (Date.now() - start) / 1000)),
          );
          const response = await fetch("/api/transcribe", {
            method: "POST",
            body: form,
          });
          const r = await response.json();
          if (!response.ok) throw new Error(r.error);
          setText(r.text);
          if (openRequestedScreen(r.text)) return;
          setNotice(
            r.mock
              ? "Mock speech: sample transcript inserted. Edit it before previewing."
              : "Transcript ready. Edit it before previewing.",
          );
        } catch (e) {
          setError(e instanceof Error ? e.message : "Transcription failed.");
        } finally {
          setBusy(false);
        }
      };
      rec.start();
      setRecording(true);
      setError("");
      timer.current = setTimeout(() => {
        if (rec.state === "recording") rec.stop();
      }, 59000);
    } catch (e) {
      setError(
        e instanceof Error
          ? `${e.message} You can always type your message.`
          : "Microphone permission denied. Use text input.",
      );
    }
  }
  if (!data)
    return (
      <main className="initial">
        <AudioLines size={40} />
        <h1>Crock</h1>
        {error ? (
          <>
            <p role="alert">{error}</p>
            <button onClick={load}>Try again</button>
          </>
        ) : (
          <p>Gathering your day…</p>
        )}
      </main>
    );
  const owner = data.user.role === "OWNER";
  const zone = data.user.timeZone;
  const selected = data.day;
  const now = DateTime.fromISO(data.serverNow).setZone(zone);
  const selectedDate = DateTime.fromISO(selected, { zone });
  const today = selected === data.today;
  const navigate = (id: string) => {
    setTab(id);
    if (id === "today") setDay("");
  };
  const pending = data.tasks.filter((t) => t.status !== "DONE");
  const review = data.tasks.filter((t) => t.status === "READY_FOR_REVIEW");
  const due = (task: Task) =>
    task.dueAt
      ? DateTime.fromISO(task.dueAt).setZone(zone).toFormat("d LLL · h:mm a")
      : task.dueDate
        ? DateTime.fromISO(task.dueDate).toFormat("d LLL")
        : "No deadline";
  const overdue = (task: Task) =>
    task.status !== "DONE" &&
    (task.dueAt
      ? DateTime.fromISO(task.dueAt) < now
      : task.dueDate
        ? task.dueDate < now.toISODate()!
        : false);
  const taskCard = (task: Task) => (
    <article className="task-card" id={`task-${task.id}`} key={task.id}>
      <div className="task-top">
        <span className={`status ${task.status.toLowerCase()}`}>
          {labels[task.status]}
        </span>
        <span className="project-tag">{task.project?.name || "General"}</span>
      </div>
      <h3>{task.title}</h3>
      {task.description && (
        <p className="task-description">{task.description}</p>
      )}
      <div className="task-meta">
        <span>
          <span className="avatar tiny">{task.assignee.name.slice(0, 1)}</span>
          {task.assignee.name}
        </span>
        <span className={overdue(task) ? "overdue" : ""}>
          <CalendarDays size={14} />
          {due(task)}
          {overdue(task) ? " · Overdue" : ""}
        </span>
      </div>
      {task.deliveryLink && (
        <a
          className="delivery"
          href={task.deliveryLink}
          target="_blank"
          rel="noopener noreferrer"
        >
          <ExternalLink size={15} />
          Open delivery
        </a>
      )}
      <div className="task-actions">
        {task.assignee.id === data.user.id &&
          ["TODO", "IN_PROGRESS"].includes(task.status) && (
            <button
              disabled={busy}
              onClick={() => {
                const active = data.timeEntries.find(
                  (e) =>
                    e.taskId === task.id &&
                    !e.endedAt &&
                    e.userId === data.user.id,
                );
                void run(
                  active
                    ? { kind: "time", operation: "stop", entryId: active.id }
                    : { kind: "time", operation: "start", taskId: task.id },
                );
              }}
            >
              {data.timeEntries.some(
                (e) =>
                  e.taskId === task.id &&
                  !e.endedAt &&
                  e.userId === data.user.id,
              )
                ? "Stop timer"
                : "Start timer"}
            </button>
          )}
        {task.status === "TODO" && (
          <button
            disabled={busy}
            onClick={() =>
              run({ kind: "task", id: task.id, status: "IN_PROGRESS" })
            }
          >
            Start task
          </button>
        )}
        {task.status === "IN_PROGRESS" && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              void run({
                kind: "task",
                id: task.id,
                status: "READY_FOR_REVIEW",
                deliveryLink: f.get("link"),
              });
            }}
          >
            <input
              name="link"
              type="url"
              aria-label={`Delivery link for ${task.title}`}
              placeholder="https://… delivery link"
              defaultValue={task.deliveryLink || ""}
              required
            />
            <button disabled={busy}>Submit for review</button>
          </form>
        )}
        {owner && task.status === "READY_FOR_REVIEW" && (
          <>
            <button
              className="primary compact"
              disabled={busy}
              onClick={() => run({ kind: "task", id: task.id, status: "DONE" })}
            >
              <Check size={16} />
              Mark done
            </button>
            <button
              disabled={busy}
              onClick={() =>
                run({ kind: "task", id: task.id, status: "IN_PROGRESS" })
              }
            >
              Send back
            </button>
          </>
        )}
        {owner && task.status === "DONE" && (
          <button
            disabled={busy}
            onClick={() =>
              run({ kind: "task", id: task.id, status: "IN_PROGRESS" })
            }
          >
            Reopen
          </button>
        )}
      </div>
    </article>
  );
  const navigation = [
    { id: "today", label: owner ? "Today" : "My day", icon: LayoutDashboard },
    { id: "tasks", label: owner ? "Team tasks" : "My tasks", icon: Users },
    { id: "notes", label: "Notes & ideas", icon: FileText },
    { id: "reminders", label: "Reminders", icon: Bell },
    { id: "progress", label: "Work progress", icon: ClipboardList },
    { id: "inbox", label: "Inbox", icon: Send },
  ];
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link href="/" className="brand">
          <span className="brand-icon">
            <AudioLines size={23} />
          </span>
          daily assistant<span className="brand-dot">.</span>
        </Link>
        <div className="workspace-label">YOUR WORKSPACE</div>
        <nav>
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={tab === id ? "nav-item active" : "nav-item"}
              onClick={() => navigate(id)}
            >
              <Icon size={19} />
              {label}
              {id === "tasks" && (
                <span className="nav-count">{pending.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="quiet-note">
            <Sparkles size={20} />
            <strong>Make space for good work.</strong>
            <p>
              Capture the little things.
              <br />
              Keep the big picture clear.
            </p>
          </div>
          <div className="profile">
            <span className="avatar">{data.user.name.slice(0, 1)}</span>
            <div>
              <strong>{data.user.name}</strong>
              <small>{owner ? "Creative director" : "Creative team"}</small>
            </div>
            <button
              className="icon-button"
              title="Sign out"
              onClick={() => signOut({ callbackUrl: "/login" })}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <span>
            My workspace <span className="slash">/</span>{" "}
            <strong>{navigation.find((n) => n.id === tab)?.label}</strong>
          </span>
          <div>
            <span className="timezone">{zone}</span>
            <button
              className="icon-button mobile-signout"
              aria-label="Sign out"
              onClick={() => signOut({ callbackUrl: "/login" })}
            >
              <LogOut size={18} />
            </button>
            <span className="avatar mobile-avatar">
              {data.user.name.slice(0, 1)}
            </span>
          </div>
        </header>
        <main className="content">
          <div className="page-heading">
            <div>
              <span className="eyebrow">
                {now.toFormat("cccc, d LLLL yyyy").toUpperCase()}
              </span>
              <h1>
                {tab === "progress"
                  ? "Hours and progress, together."
                  : tab === "inbox"
                    ? "Your team, in the loop."
                    : tab === "today"
                      ? `${today ? "A little clarity for today" : "A look back"}, ${data.user.name.split(" ")[0]}.`
                      : tab === "tasks"
                        ? owner
                          ? "Good work, together."
                          : "Your next great work."
                        : tab === "notes"
                          ? "Give your ideas a home."
                          : "One less thing to remember."}
              </h1>
              <p>
                {tab === "progress"
                  ? "Reviewed desktop activity and logged time, tied to real tasks."
                  : tab === "inbox"
                    ? "Private reminders and messages from your team."
                    : tab === "today"
                      ? "Your day at a glance. Capture a moment, move something forward."
                      : tab === "tasks"
                        ? "From first thought to final delivery. Keep everyone in sync."
                        : tab === "notes"
                          ? "A place for sparks, thoughts, and the details worth keeping."
                          : "Private reminders, delivered when you need them."}
              </p>
            </div>
            <button
              className="primary"
              onClick={() =>
                setModal(
                  tab === "inbox"
                    ? "send_message"
                    : tab === "notes"
                      ? "save_note"
                      : tab === "reminders"
                        ? "create_reminder"
                        : tab === "tasks" && owner
                          ? "assign_task"
                          : "log_activity",
                )
              }
            >
              <Plus size={18} />
              {tab === "inbox"
                ? "New message"
                : tab === "notes"
                  ? "New note"
                  : tab === "reminders"
                    ? "Add reminder"
                    : tab === "tasks" && owner
                      ? "Assign task"
                      : "Log activity"}
            </button>
          </div>
          {(data.mock.assistant || data.mock.email) && (
            <div className="demo-banner">
              <span className="demo-label">LOCAL DEMO</span>
              {[
                data.mock.assistant ? "Assistant" : null,
                data.mock.email ? "email" : null,
              ]
                .filter(Boolean)
                .join(", ")}{" "}
              use mock providers. Your changes are saved.
            </div>
          )}
          {error && (
            <div className="feedback error" role="alert">
              {error}
              <button
                className="icon-button"
                aria-label="Dismiss error"
                onClick={() => setError("")}
              >
                <X size={17} />
              </button>
            </div>
          )}
          {notice && (
            <div className="feedback success" role="status">
              {notice}
              <button
                className="icon-button"
                aria-label="Dismiss notification"
                onClick={() => setNotice("")}
              >
                <X size={17} />
              </button>
            </div>
          )}
          {data.notifications.some((n) => !n.readAt) && (
            <div className="feedback success" role="status">
              <span>
                {data.notifications.filter((n) => !n.readAt).length} unread
                notifications ·{" "}
                {data.notifications.find((n) => !n.readAt)?.title}
              </span>
              <button onClick={() => setTab("inbox")}>Open inbox</button>
            </div>
          )}
          {tab === "inbox" && (
            <section className="panel">
              <h2>Your inbox</h2>
              <p className="section-subtitle">
                Reminders, assignments and team messages. Refreshes every 10
                seconds while the app is visible.
              </p>
              {data.notifications.map((n) => (
                <article className="reminder-row" key={n.id}>
                  <div>
                    <h3>{n.title}</h3>
                    <p>{n.body}</p>
                    <small>
                      {DateTime.fromISO(n.createdAt)
                        .setZone(zone)
                        .toFormat("d LLL h:mm a")}
                    </small>
                  </div>
                  {!n.readAt && (
                    <button
                      disabled={busy}
                      onClick={() =>
                        run({ kind: "read-notification", id: n.id })
                      }
                    >
                      Mark read
                    </button>
                  )}
                </article>
              ))}
              {!data.notifications.length && (
                <Empty text="No notifications yet." />
              )}
              <button onClick={() => setModal("send_message")}>
                New in-app message
              </button>
            </section>
          )}
          {tab === "progress" && (
            <>
              <div className="date-toolbar">
                <label>
                  Report date
                  <input
                    type="date"
                    value={selected}
                    onChange={(e) => setDay(e.target.value)}
                  />
                </label>
                <button onClick={() => setDay("")}>Current day</button>
              </div>
              <WorkProgress
                userId={data.user.id}
                zone={zone}
                day={selected}
                serverNow={data.serverNow}
                tasks={data.tasks}
                entries={data.timeEntries}
                devices={data.devices}
                samples={data.desktopSamples}
                busy={busy}
                onAction={run}
              />
            </>
          )}
          {relatedTask && (
            <div className="feedback success">
              <span>Activity saved. Also mark “{relatedTask.title}” done?</span>
              <button
                disabled={busy}
                onClick={async () => {
                  if (
                    await run({
                      kind: "task",
                      id: relatedTask.id,
                      status: "DONE",
                    })
                  )
                    setRelatedTask(null);
                }}
              >
                Mark task done
              </button>
              <button
                aria-label="Dismiss related task"
                className="icon-button"
                onClick={() => setRelatedTask(null)}
              >
                <X size={17} />
              </button>
            </div>
          )}
          {tab === "today" && (
            <>
              <section className="capture">
                <div className="capture-label">
                  <span>
                    <Sparkles size={18} />
                    What’s on your mind?
                  </span>
                  <small>YOUR DAILY ASSISTANT</small>
                </div>
                <textarea
                  aria-label="Message your assistant"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="I reviewed the Gandhari first cut this morning…"
                  rows={2}
                />
                <div className="capture-bottom">
                  <label className="voice-language">
                    Voice language
                    <select
                      aria-label="Voice language"
                      value={language}
                      disabled={recording}
                      onChange={(e) => setLanguage(e.target.value)}
                    >
                      <option value="en">English</option>
                      <option value="hi">हिन्दी · Hindi</option>
                      <option value="ta">தமிழ் · Tamil</option>
                      {!data.mock.speech && (
                        <option value="auto">Auto / mixed</option>
                      )}
                    </select>
                  </label>
                  <span>
                    {recording
                      ? "Recording… tap stop when you’re done."
                      : "Log a moment. Save an idea. Delegate a task."}
                  </span>
                  <div>
                    <button
                      className={`mic ${recording ? "recording" : ""}`}
                      aria-label={
                        recording ? "Stop recording" : "Start recording"
                      }
                      disabled={busy}
                      onClick={microphone}
                    >
                      {recording ? <Square size={18} /> : <Mic size={19} />}
                    </button>
                    <button
                      className="primary compact"
                      disabled={busy || recording || !text.trim()}
                      onClick={ask}
                    >
                      {busy ? (
                        <LoaderCircle className="spin" size={16} />
                      ) : (
                        <Send size={16} />
                      )}
                      Preview
                    </button>
                  </div>
                </div>
              </section>
              <p className="section-subtitle">
                {data.mock.speech
                  ? "Voice uses your browser’s speech service when supported; it may send audio to that service."
                  : "Voice uses configured server transcription."}{" "}
                {data.mock.assistant
                  ? "The demo interpreter understands English sample commands. General Hindi/Tamil or mixed-language actions require the live assistant provider."
                  : ""}
              </p>
              <div className="quick-actions">
                {(Object.entries(actionLabels) as [Action["action"], string][])
                  .filter(([id]) => owner || id !== "assign_task")
                  .map(([id, label]) => (
                    <button key={id} onClick={() => setModal(id)}>
                      <Plus size={14} />
                      {label}
                    </button>
                  ))}
                <button
                  onClick={() => {
                    setText(
                      "What did I do yesterday, and what is still pending?",
                    );
                  }}
                >
                  <Sparkles size={14} />
                  Yesterday’s recap
                </button>
              </div>
              <div className="date-toolbar">
                <h2>
                  {today
                    ? "Today’s overview"
                    : `History · ${selectedDate.toFormat("d LLLL yyyy")}`}{" "}
                  {loading && <LoaderCircle size={16} className="spin" />}
                </h2>
                <div>
                  <button
                    className="icon-button"
                    aria-label="Previous day"
                    onClick={() =>
                      setDay(selectedDate.minus({ days: 1 }).toISODate()!)
                    }
                  >
                    <ChevronLeft size={18} />
                  </button>
                  <input
                    aria-label="Selected day"
                    type="date"
                    value={selected}
                    onChange={(e) => e.target.value && setDay(e.target.value)}
                  />
                  <button
                    className="icon-button"
                    aria-label="Next day"
                    onClick={() =>
                      setDay(selectedDate.plus({ days: 1 }).toISODate()!)
                    }
                  >
                    <ChevronRight size={18} />
                  </button>
                  {!today && <button onClick={() => setDay("")}>Today</button>}
                </div>
              </div>
              {!today && (
                <p className="history-notice">
                  You’re viewing {selectedDate.toFormat("d LLLL yyyy")}, not
                  today. Current day:{" "}
                  {DateTime.fromISO(data.today).toFormat("d LLLL yyyy")} ({zone}
                  ). New captures use the time in their preview.
                </p>
              )}
              <div className="stat-grid">
                <div>
                  <span className="stat-icon mint">
                    <CheckCheck size={20} />
                  </span>
                  <div>
                    <strong>
                      {data.activities.length + data.completed.length}
                    </strong>
                    <span>Moments & completions</span>
                  </div>
                </div>
                <div>
                  <span className="stat-icon amber">
                    <ClipboardList size={20} />
                  </span>
                  <div>
                    <strong>{pending.length}</strong>
                    <span>Tasks currently pending</span>
                  </div>
                </div>
                <div>
                  <span className="stat-icon lavender">
                    <Users size={20} />
                  </span>
                  <div>
                    <strong>
                      {owner
                        ? data.tasks.filter(
                            (t) =>
                              t.assignedById === data.user.id &&
                              t.status !== "DONE",
                          ).length
                        : review.length}
                    </strong>
                    <span>
                      {owner ? "Active delegations" : "Ready for review"}
                    </span>
                  </div>
                </div>
              </div>
              <div className="dashboard-grid">
                <section className="panel activity-panel">
                  <div className="section-heading">
                    <h2>
                      <Activity size={19} />
                      What I did
                    </h2>
                    <span className="count">{data.activities.length}</span>
                  </div>
                  <p className="section-subtitle">
                    A little progress, one moment at a time.
                  </p>
                  <div className="timeline">
                    {data.activities.map((a) => (
                      <article
                        id={`activity-${a.id}`}
                        key={a.id}
                        className="timeline-item"
                      >
                        <span
                          className={`timeline-icon ${a.category === "PERSONAL" ? "personal" : ""}`}
                        >
                          <Check size={14} />
                        </span>
                        <div>
                          <time>
                            {DateTime.fromISO(a.happenedAt)
                              .setZone(zone)
                              .toFormat("h:mm a")}
                          </time>
                          <h3>{a.description}</h3>
                          <span className="mini-tag">
                            {a.project?.name ||
                              (a.category === "PERSONAL" ? "Personal" : "Work")}
                          </span>
                        </div>
                      </article>
                    ))}
                    {!data.activities.length && (
                      <Empty text="No moments logged for this day. Add an activity to start your timeline." />
                    )}
                  </div>
                  {data.completed.length > 0 && (
                    <div className="completed">
                      <h3>
                        <CheckCheck size={16} />
                        Tasks completed this day
                      </h3>
                      {data.completed.map((t) => (
                        <p key={t.id}>
                          {t.title}
                          <span className="muted"> · {t.assignee.name}</span>
                        </p>
                      ))}
                    </div>
                  )}
                  <button
                    className="text-button"
                    onClick={() => setModal("log_activity")}
                  >
                    <Plus size={16} />
                    Add a moment
                  </button>
                </section>
                <section className="panel">
                  <div className="section-heading">
                    <h2>
                      <ClipboardList size={19} />
                      What’s pending
                    </h2>
                    <span className="count">{pending.length}</span>
                  </div>
                  <p className="section-subtitle">
                    Current open work · across all dates.
                  </p>
                  {pending.slice(0, 4).map((t) => (
                    <button
                      key={t.id}
                      className="pending-row"
                      onClick={() => setTab("tasks")}
                    >
                      <span className="empty-check" />
                      <span>
                        <strong>{t.title}</strong>
                        <small className={overdue(t) ? "overdue" : ""}>
                          {t.assignee.name} · {due(t)}
                          {overdue(t) ? " · Overdue" : ""}
                        </small>
                      </span>
                      <span className={`status ${t.status.toLowerCase()}`}>
                        {labels[t.status]}
                      </span>
                    </button>
                  ))}
                  {data.reminders
                    .filter((r) => r.state !== "SENT")
                    .slice(0, 2)
                    .map((r) => (
                      <div className="pending-row" key={r.id}>
                        <Bell size={17} />
                        <span>
                          <strong>{r.message}</strong>
                          <small>
                            {DateTime.fromISO(r.scheduledAt)
                              .setZone(zone)
                              .toFormat("d LLL · h:mm a")}{" "}
                            · {r.state.toLowerCase()}
                          </small>
                        </span>
                      </div>
                    ))}
                  {!pending.length &&
                    !data.reminders.some((r) => r.state !== "SENT") && (
                      <Empty text="A clear slate. Nothing pending right now." />
                    )}
                  <button
                    className="text-button"
                    onClick={() => setTab("tasks")}
                  >
                    View all tasks
                  </button>
                </section>
              </div>
              <section className="review-section">
                <div className="section-heading">
                  <div>
                    <h2>
                      <CheckCheck size={20} />
                      {owner ? "Ready for your review" : "Submitted for review"}
                      <span className="count">{review.length}</span>
                    </h2>
                    <p className="section-subtitle">
                      {owner
                        ? "The team has made progress. Your eye makes it better."
                        : "Your deliveries, ready for the next step."}
                    </p>
                  </div>
                </div>
                <div className="task-grid">{review.map(taskCard)}</div>
                {!review.length && (
                  <Empty text="No deliveries waiting for review." />
                )}
              </section>
              {owner && (
                <section className="assigned-section">
                  <div className="section-heading">
                    <h2>
                      <Users size={20} />
                      Assigned by me
                    </h2>
                    <button
                      className="text-button"
                      onClick={() => setTab("tasks")}
                    >
                      View all
                    </button>
                  </div>
                  <div className="assignment-table">
                    <div className="table-head">
                      <span>ASSIGNMENT</span>
                      <span>TEAM MEMBER</span>
                      <span>DUE</span>
                      <span>STATUS</span>
                    </div>
                    {data.tasks
                      .filter((t) => t.assignedById === data.user.id)
                      .slice(0, 5)
                      .map((t) => (
                        <div key={t.id}>
                          <strong>{t.title}</strong>
                          <span>{t.assignee.name}</span>
                          <span>{due(t)}</span>
                          <span className={`status ${t.status.toLowerCase()}`}>
                            {labels[t.status]}
                          </span>
                        </div>
                      ))}
                  </div>
                </section>
              )}
            </>
          )}
          {tab === "tasks" && (
            <>
              <div className="filters">
                <label className="search">
                  <Search size={18} />
                  <input
                    placeholder="Find a task…"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
                <select
                  aria-label="Project filter"
                  value={project}
                  onChange={(e) => setProject(e.target.value)}
                >
                  <option value="">All projects</option>
                  {data.projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="task-grid">
                {data.tasks
                  .filter(
                    (t) =>
                      (!project || t.projectId === project) &&
                      t.title.toLowerCase().includes(query.toLowerCase()),
                  )
                  .map(taskCard)}
              </div>
              {!data.tasks.length && (
                <Empty text="No assignments yet. New work will appear here." />
              )}
              {owner && data.imports.length > 0 && (
                <section className="panel">
                  <h2>WhatsApp assignments to resolve</h2>
                  {data.imports.map((i) => (
                    <article key={i.id}>
                      <p>{i.text}</p>
                      <p className="muted">{i.reason}</p>
                      <button onClick={() => setModal("assign_task")}>
                        Assign manually
                      </button>
                    </article>
                  ))}
                </section>
              )}
            </>
          )}
          {tab === "notes" && (
            <>
              <div className="filters">
                <select
                  aria-label="Filter notes by project"
                  value={project}
                  onChange={(e) => setProject(e.target.value)}
                >
                  <option value="">All projects</option>
                  {data.projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
                <span className="muted">
                  Private by default. Share only when you choose.
                </span>
              </div>
              <div className="notes-grid">
                {data.notes
                  .filter((n) => !project || n.projectId === project)
                  .map((n) => (
                    <article
                      key={n.id}
                      id={`note-${n.id}`}
                      className="note-card"
                    >
                      <span className="mini-tag">
                        {n.project?.name || "Personal notebook"}
                      </span>
                      <h2>{n.title}</h2>
                      <p>{n.body}</p>
                      <footer>
                        <span>
                          {n.visibility === "PRIVATE"
                            ? "Only you"
                            : "Shared with team"}
                        </span>
                        {n.authorId === data.user.id && (
                          <button
                            disabled={busy}
                            onClick={() =>
                              run({
                                kind: "sharing",
                                id: n.id,
                                visibility:
                                  n.visibility === "PRIVATE"
                                    ? "TEAM"
                                    : "PRIVATE",
                              })
                            }
                          >
                            {n.visibility === "PRIVATE"
                              ? "Share with team"
                              : "Make private"}
                          </button>
                        )}
                      </footer>
                    </article>
                  ))}
              </div>
              {!data.notes.length && (
                <Empty text="Your next idea belongs here. Save your first note." />
              )}
            </>
          )}
          {tab === "reminders" && (
            <section className="panel">
              {data.reminders.map((r) => (
                <article key={r.id} className="reminder-row">
                  <span className="stat-icon amber">
                    <Bell size={20} />
                  </span>
                  <div>
                    <h3>{r.message}</h3>
                    <p>
                      {DateTime.fromISO(r.scheduledAt)
                        .setZone(zone)
                        .toFormat("cccc, d LLL · h:mm a ZZZZ")}
                    </p>
                    {r.lastError && (
                      <small className="error">
                        {r.lastError} · Attempt {r.attemptCount}/5
                      </small>
                    )}
                  </div>
                  <span
                    className={`status ${r.state === "SENT" ? "done" : r.state === "FAILED" ? "failed" : "todo"}`}
                  >
                    {r.state.toLowerCase()}
                  </span>
                </article>
              ))}
              {!data.reminders.length && (
                <Empty text="Nothing to remember just yet. Add a private reminder." />
              )}
              <p className="muted small">
                {data.mock.email
                  ? "Mock email delivery is recorded locally."
                  : "Reminders are emailed to your account address."}{" "}
                The scheduled worker must be running.
              </p>
            </section>
          )}
          <footer className="page-footer">
            <AudioLines size={15} />A little less in your head. A little more in
            your day.
          </footer>
        </main>
      </div>
      <nav className="mobile-nav">
        {navigation.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            className={tab === id ? "active" : ""}
            onClick={() => navigate(id)}
          >
            <Icon size={21} />
            <span>{label}</span>
          </button>
        ))}
      </nav>
      {preview?.actions && preview.actions.length > 1 ? (
        <BatchPreview
          key={preview.id}
          actions={preview.actions}
          timeZone={zone}
          employees={data.employees}
          contacts={data.contacts}
          projects={data.projects}
          busy={busy}
          error={error}
          onClose={() => setPreview(null)}
          onSave={async (actions) => {
            if (await run({ kind: "confirm", id: preview.id, actions })) {
              setPreview(null);
              setText("");
            }
          }}
        />
      ) : (
        (modal || preview) && (
          <ActionDialog
            error={error}
            data={data}
            type={preview?.action.action || modal!}
            preview={preview}
            busy={busy}
            onClose={() => {
              setModal(null);
              setPreview(null);
            }}
            onSave={async (action) => {
              const ok = await run(
                preview
                  ? { kind: "confirm", id: preview.id, action }
                  : { kind: "manual", action },
              );
              if (ok) {
                setModal(null);
                setPreview(null);
                setText("");
              }
            }}
          />
        )
      )}
      {summary && (
        <div className="modal-backdrop">
          <section
            className="dialog summary-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="summary-title"
          >
            <div className="section-heading">
              <h2 id="summary-title">Your recap · {summary.day}</h2>
              <button
                className="icon-button"
                aria-label="Close recap"
                onClick={() => setSummary(null)}
              >
                <X />
              </button>
            </div>
            <h3>What you did on {summary.day}</h3>
            {summary.activities.length ? (
              summary.activities.map((a) => (
                <p key={a.id}>
                  <a
                    href={`/#activity-${a.id}`}
                    onClick={() => {
                      setDay(summary.day);
                      setTab("today");
                      setSummary(null);
                    }}
                  >
                    {a.description}
                  </a>
                </p>
              ))
            ) : (
              <p>No activities recorded for this day.</p>
            )}
            <h3>Tasks completed on {summary.day}</h3>
            {summary.completed.length ? (
              summary.completed.map((t) => <p key={t.id}>{t.title}</p>)
            ) : (
              <p>No task completions recorded.</p>
            )}
            <h3>Currently pending · all dates</h3>
            {summary.pending.length ? (
              summary.pending.map((t) => (
                <p key={t.id}>
                  <a
                    href={`/#task-${t.id}`}
                    onClick={() => {
                      setTab("tasks");
                      setSummary(null);
                    }}
                  >
                    {t.title}
                  </a>{" "}
                  · {labels[t.status]}
                </p>
              ))
            ) : (
              <p>No open tasks.</p>
            )}
            {summary.reminders.map((r) => (
              <p key={r.id}>
                Reminder: {r.message} · {r.state.toLowerCase()}
              </p>
            ))}
            <h3>Reported hours · {summary.day}</h3>
            {summary.workTime?.length ? (
              summary.workTime.map((t) => (
                <p key={t.taskId}>
                  {t.title} · {t.person} · {(t.seconds / 3600).toFixed(2)} h
                </p>
              ))
            ) : (
              <p>
                No reviewed or logged hours for this day. Task status alone does
                not measure time worked.
              </p>
            )}
            <h3>Delegated work · all dates</h3>
            {summary.delegated.length ? (
              summary.delegated.map((t) => (
                <p key={t.id}>
                  {t.title} · {t.assignee.name} · {labels[t.status]}
                </p>
              ))
            ) : (
              <p>No delegated work recorded.</p>
            )}
            <p className="muted small">
              Based only on saved records. Activities outside the app appear
              after you log them.
            </p>
          </section>
        </div>
      )}
    </div>
  );
}
function Empty({ text }: { text: string }) {
  return (
    <div className="empty-state">
      <span>
        <Sparkles size={23} />
      </span>
      <p>{text}</p>
    </div>
  );
}
function ActionDialog({
  error,
  data,
  type,
  preview,
  busy,
  onClose,
  onSave,
}: {
  error: string;
  data: Data;
  type: Action["action"];
  preview: Preview | null;
  busy: boolean;
  onClose: () => void;
  onSave: (action: unknown) => Promise<void>;
}) {
  const action = preview?.action;
  const zone = data.user.timeZone;
  const now = DateTime.now().setZone(zone);
  const [timed, setTimed] = useState(
    !!(action?.action === "assign_task" && action.dueAt),
  );
  const local = (s?: string) =>
    s
      ? DateTime.fromISO(s, { zone })
          .setZone(zone)
          .toFormat("yyyy-MM-dd'T'HH:mm")
      : "";
  return (
    <div className="modal-backdrop">
      <section
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="action-title"
      >
        <div className="section-heading">
          <div>
            <span className="eyebrow">
              {preview ? "REVIEW & CONFIRM" : "MAKE A LITTLE PROGRESS"}
            </span>
            <h2 id="action-title">{actionLabels[type]}</h2>
          </div>
          <button
            className="icon-button"
            aria-label="Close form"
            onClick={onClose}
          >
            <X />
          </button>
        </div>
        {preview && (
          <p className="preview-intro">
            Nothing has been saved yet. Edit any details below, then confirm.
          </p>
        )}
        {error && (
          <p className="feedback error" role="alert">
            {error}
          </p>
        )}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const value = (key: string) => String(f.get(key) || "");
            const projectId = value("projectId") || undefined;
            let result: unknown;
            if (type === "send_message")
              result = {
                action: type,
                recipientId: value("recipientId"),
                message: value("message"),
              };
            else if (type === "log_activity")
              result = {
                action: type,
                description: value("description"),
                category: value("category"),
                happenedAt: value("happenedAt"),
                projectId,
                relatedTaskId:
                  action?.action === "log_activity"
                    ? action.relatedTaskId
                    : undefined,
              };
            else if (type === "save_note")
              result = {
                action: type,
                title: value("title"),
                body: value("body"),
                visibility: value("visibility"),
                projectId,
              };
            else if (type === "create_reminder")
              result = {
                action: type,
                message: value("message"),
                scheduledAt: value("scheduledAt"),
              };
            else
              result = {
                action: type,
                title: value("title"),
                description: value("description"),
                assigneeId: value("assigneeId"),
                projectId,
                ...(value("due")
                  ? timed
                    ? { dueAt: value("due") }
                    : { dueDate: value("due") }
                  : {}),
              };
            await onSave(result);
          }}
        >
          {type === "send_message" && (
            <>
              <label>
                Recipient
                <select
                  name="recipientId"
                  required
                  defaultValue={
                    action?.action === "send_message" ? action.recipientId : ""
                  }
                >
                  <option value="" disabled>
                    Choose a team member
                  </option>
                  {data.contacts.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Message
                <textarea
                  name="message"
                  required
                  maxLength={4000}
                  defaultValue={
                    action?.action === "send_message" ? action.message : ""
                  }
                />
              </label>
              <p className="muted">
                Delivery: in-app inbox only. Confirm the recipient before
                sending.
              </p>
            </>
          )}
          {type === "log_activity" && (
            <>
              <label>
                What did you do?
                <textarea
                  name="description"
                  autoFocus
                  required
                  maxLength={4000}
                  defaultValue={
                    action?.action === "log_activity" ? action.description : ""
                  }
                  placeholder="Reviewed the Gandhari first cut"
                />
              </label>
              <div className="form-row">
                <label>
                  When it happened
                  <input
                    name="happenedAt"
                    type="datetime-local"
                    required
                    defaultValue={
                      action?.action === "log_activity"
                        ? local(action.happenedAt)
                        : now.toFormat("yyyy-MM-dd'T'HH:mm")
                    }
                  />
                </label>
                <label>
                  Category
                  <select
                    name="category"
                    defaultValue={
                      action?.action === "log_activity"
                        ? action.category
                        : "WORK"
                    }
                  >
                    <option value="WORK">Work</option>
                    <option value="PERSONAL">Personal</option>
                  </select>
                </label>
              </div>
            </>
          )}
          {type === "save_note" && (
            <>
              <label>
                Title
                <input
                  name="title"
                  autoFocus
                  required
                  maxLength={500}
                  defaultValue={
                    action?.action === "save_note" ? action.title : ""
                  }
                />
              </label>
              <label>
                Your idea
                <textarea
                  name="body"
                  required
                  maxLength={4000}
                  rows={4}
                  defaultValue={
                    action?.action === "save_note" ? action.body : ""
                  }
                />
              </label>
              <label>
                Who can see this?
                <select
                  name="visibility"
                  defaultValue={
                    action?.action === "save_note"
                      ? action.visibility
                      : "PRIVATE"
                  }
                >
                  <option value="PRIVATE">Only me · private</option>
                  <option value="TEAM">Share with the team</option>
                </select>
              </label>
            </>
          )}
          {type === "create_reminder" && (
            <>
              <label>
                Remind me to
                <input
                  name="message"
                  autoFocus
                  required
                  maxLength={4000}
                  defaultValue={
                    action?.action === "create_reminder" ? action.message : ""
                  }
                />
              </label>
              <label>
                Date and time
                <input
                  name="scheduledAt"
                  type="datetime-local"
                  required
                  defaultValue={
                    action?.action === "create_reminder"
                      ? local(action.scheduledAt)
                      : now.plus({ hours: 1 }).toFormat("yyyy-MM-dd'T'HH:mm")
                  }
                />
              </label>
              <p className="muted small">Only you can see this reminder.</p>
            </>
          )}
          {type === "assign_task" && (
            <>
              <label>
                Task title
                <input
                  name="title"
                  autoFocus
                  required
                  maxLength={500}
                  defaultValue={
                    action?.action === "assign_task" ? action.title : ""
                  }
                />
              </label>
              <label>
                Details
                <textarea
                  name="description"
                  maxLength={4000}
                  defaultValue={
                    action?.action === "assign_task" ? action.description : ""
                  }
                />
              </label>
              <label>
                Assign to
                <select
                  name="assigneeId"
                  aria-label="Assign to"
                  required
                  defaultValue={
                    action?.action === "assign_task" ? action.assigneeId : ""
                  }
                >
                  <option value="" disabled>
                    Choose a team member
                  </option>
                  {data.employees.map((e) => (
                    <option key={e.id} value={e.id}>
                      {e.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={timed}
                  onChange={(e) => setTimed(e.target.checked)}
                />
                Include a specific deadline time
              </label>
              <label>
                Due {timed ? "date and time" : "date"} · optional
                <input
                  key={String(timed)}
                  name="due"
                  type={timed ? "datetime-local" : "date"}
                  defaultValue={
                    action?.action === "assign_task"
                      ? timed
                        ? local(action.dueAt)
                        : action.dueDate || ""
                      : ""
                  }
                />
              </label>
            </>
          )}
          {type !== "create_reminder" && type !== "send_message" && (
            <label>
              Project · optional
              <select
                name="projectId"
                defaultValue={
                  action && "projectId" in action ? action.projectId || "" : ""
                }
              >
                <option value="">No project</option>
                {data.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="muted small">
            All times in {zone}.{" "}
            {type === "assign_task" && !timed
              ? "A date-only deadline has no implied time."
              : ""}
          </p>
          <div className="dialog-actions">
            <button type="button" onClick={onClose}>
              Cancel
            </button>
            <button className="primary" disabled={busy}>
              {busy ? "Saving…" : preview ? "Confirm & save" : "Save"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
