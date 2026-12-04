"use client";
import { useState } from "react";
import { DateTime } from "luxon";
import { X } from "lucide-react";
import type { Action } from "@/lib/actions";

export default function BatchPreview({
  actions,
  timeZone,
  employees,
  contacts,
  projects,
  busy,
  error,
  onClose,
  onSave,
}: {
  actions: Action[];
  timeZone: string;
  employees: { id: string; name: string }[];
  contacts: { id: string; name: string }[];
  projects: { id: string; name: string }[];
  busy: boolean;
  error: string;
  onClose: () => void;
  onSave: (actions: Action[]) => Promise<void>;
}) {
  const [draft, setDraft] = useState(actions);
  const change = (index: number, patch: Record<string, unknown>) =>
    setDraft((old) =>
      old.map((a, i) => (i === index ? ({ ...a, ...patch } as Action) : a)),
    );
  const local = (value: string) =>
    DateTime.fromISO(value, { zone: timeZone })
      .setZone(timeZone)
      .toFormat("yyyy-MM-dd'T'HH:mm:ss.SSS");
  const labels = {
    send_message: "Send an in-app message",
    log_activity: "Log the review",
    create_reminder: "Schedule a reminder",
    save_note: "Save a note",
    assign_task: "Assign a task",
  };
  return (
    <div className="modal-backdrop">
      <section
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="batch-title"
      >
        <div className="section-heading">
          <h2 id="batch-title">Review {draft.length} actions</h2>
          <button
            aria-label="Close preview"
            className="icon-button"
            disabled={busy}
            onClick={onClose}
          >
            <X />
          </button>
        </div>
        <p className="preview-intro">
          Nothing is saved yet. Review both actions, then save them together.
          Times are in {timeZone}; relative reminders are calculated when this
          preview is created.
        </p>
        {error && (
          <p role="alert" className="feedback error">
            {error}
          </p>
        )}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            await onSave(draft);
          }}
        >
          {draft.map((a, index) => (
            <fieldset key={index} className="batch-action">
              <legend>{labels[a.action]}</legend>
              {a.action === "send_message" && (
                <>
                  <label>
                    Recipient
                    <select
                      value={a.recipientId}
                      onChange={(e) =>
                        change(index, { recipientId: e.target.value })
                      }
                    >
                      {contacts.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Message
                    <textarea
                      required
                      maxLength={4000}
                      value={a.message}
                      onChange={(e) =>
                        change(index, { message: e.target.value })
                      }
                    />
                  </label>
                  <p>Delivery: in-app inbox only.</p>
                </>
              )}
              {a.action === "log_activity" && (
                <>
                  <label>
                    Activity description
                    <textarea
                      required
                      maxLength={4000}
                      value={a.description}
                      onChange={(e) =>
                        change(index, { description: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    When it happened
                    <input
                      type="datetime-local"
                      step="0.001"
                      required
                      value={local(a.happenedAt)}
                      onChange={(e) =>
                        change(index, { happenedAt: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    Category
                    <select
                      value={a.category}
                      onChange={(e) =>
                        change(index, { category: e.target.value })
                      }
                    >
                      <option value="WORK">Work</option>
                      <option value="PERSONAL">Personal</option>
                    </select>
                  </label>
                </>
              )}
              {a.action === "create_reminder" && (
                <>
                  <label>
                    Reminder message
                    <input
                      required
                      maxLength={4000}
                      value={a.message}
                      onChange={(e) =>
                        change(index, { message: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    Reminder time
                    <input
                      type="datetime-local"
                      step="0.001"
                      required
                      value={local(a.scheduledAt)}
                      onChange={(e) =>
                        change(index, { scheduledAt: e.target.value })
                      }
                    />
                  </label>
                  <p className="muted small">
                    {DateTime.fromISO(a.scheduledAt, { zone: timeZone })
                      .setZone(timeZone)
                      .toFormat("cccc, d LLL yyyy · h:mm:ss a ZZZZ")}{" "}
                    · Only you
                  </p>
                </>
              )}
              {a.action === "save_note" && (
                <>
                  <label>
                    Note title
                    <input
                      required
                      value={a.title}
                      onChange={(e) => change(index, { title: e.target.value })}
                    />
                  </label>
                  <label>
                    Note body
                    <textarea
                      required
                      value={a.body}
                      onChange={(e) => change(index, { body: e.target.value })}
                    />
                  </label>
                  <label>
                    Visibility
                    <select
                      value={a.visibility}
                      onChange={(e) =>
                        change(index, { visibility: e.target.value })
                      }
                    >
                      <option value="PRIVATE">Only me</option>
                      <option value="TEAM">Share with team</option>
                    </select>
                  </label>
                </>
              )}
              {a.action === "assign_task" && (
                <>
                  <label>
                    Task title
                    <input
                      required
                      value={a.title}
                      onChange={(e) => change(index, { title: e.target.value })}
                    />
                  </label>
                  <label>
                    Task details
                    <textarea
                      value={a.description}
                      onChange={(e) =>
                        change(index, { description: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    Assign to
                    <select
                      required
                      value={a.assigneeId}
                      onChange={(e) =>
                        change(index, { assigneeId: e.target.value })
                      }
                    >
                      {employees.map((e) => (
                        <option key={e.id} value={e.id}>
                          {e.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Deadline
                    <input
                      type={a.dueAt ? "datetime-local" : "date"}
                      value={a.dueAt ? local(a.dueAt) : a.dueDate || ""}
                      onChange={(e) =>
                        change(
                          index,
                          a.dueAt
                            ? { dueAt: e.target.value || undefined }
                            : { dueDate: e.target.value || undefined },
                        )
                      }
                    />
                  </label>
                </>
              )}
              {"projectId" in a && (
                <label>
                  Project
                  <select
                    value={a.projectId || ""}
                    onChange={(e) =>
                      change(index, { projectId: e.target.value || undefined })
                    }
                  >
                    <option value="">No project</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </fieldset>
          ))}
          <div className="dialog-actions">
            <button type="button" disabled={busy} onClick={onClose}>
              Cancel
            </button>
            <button className="primary" disabled={busy}>
              {busy ? "Saving…" : "Confirm & save both"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
