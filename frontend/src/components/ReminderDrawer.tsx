import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import { notifyChanged } from "../api/review";
import {
  getReminder,
  invoiceListUrl,
  mailtoUrl,
  updateReminder,
  whatsappUrl,
  type Channel,
  type MessageUpdate,
  type SupplierMessage,
} from "../api/reminders";
import { formatDate, formatMoney } from "../format";
import { label, MESSAGE_STATUS_LABELS, TYPE_LABELS } from "../labels";

interface Props {
  messageId: number;
  onClose: () => void;
  /** The reminder's status changed: reload rows (badges) and the summary. */
  onChanged: () => void;
}

/**
 * A supplier reminder (arch 10, Phase 5; MSG-01 to MSG-09): WhatsApp and email versions,
 * editable before sending. The user sends it from their own WhatsApp or mail app.
 */
export function ReminderDrawer({ messageId, onClose, onChanged }: Props) {
  const [message, setMessage] = useState<SupplierMessage | null>(null);
  const [channel, setChannel] = useState<Channel>("WHATSAPP");
  const [whatsapp, setWhatsapp] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function show(loaded: SupplierMessage) {
    setMessage(loaded);
    setWhatsapp(loaded.whatsapp_text);
    setSubject(loaded.email_subject);
    setBody(loaded.email_body);
    if (loaded.channel) setChannel(loaded.channel);
  }

  useEffect(() => {
    const controller = new AbortController();
    getReminder(messageId, controller.signal)
      .then(show)
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : "Could not load.");
      });
    return () => controller.abort();
  }, [messageId]);

  if (!message) {
    return (
      <aside className="drawer" aria-label="Supplier reminder">
        <button type="button" className="drawer__close" onClick={onClose}>
          Close
        </button>
        {error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}
      </aside>
    );
  }

  const dirty = whatsapp !== message.whatsapp_text || subject !== message.email_subject || body !== message.email_body;
  const closed = message.status === "NOT_NEEDED" || message.status === "RESOLVED";

  async function save(changes: MessageUpdate, done?: string) {
    setBusy(true);
    setError(null);
    try {
      const edits: MessageUpdate = dirty ? { whatsapp_text: whatsapp, email_subject: subject, email_body: body } : {};
      const updated = await updateReminder(messageId, { ...edits, ...changes });
      show(updated);
      setInfo(done ?? null);
      if (changes.status) {
        notifyChanged(message!.run_id);
        onChanged();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  /** Copying or opening the app counts as sending (status "copied"); the text is saved too. */
  function sent(via: Channel, done: string) {
    void save({ channel: via, status: closed ? undefined : "COPIED" }, done);
  }

  async function copy() {
    const text = channel === "WHATSAPP" ? whatsapp : `${subject}\n\n${body}`;
    try {
      await navigator.clipboard.writeText(text);
      sent(channel, "Copied. Paste it into your WhatsApp or email.");
    } catch {
      setError("Could not copy. Select the text and copy it yourself.");
    }
  }

  return (
    <aside className="drawer" aria-label="Supplier reminder">
      <header className="drawer__header">
        <div>
          <strong>Reminder to {message.supplier_name ?? message.supplier_gstin}</strong>
          <div className="small">
            {message.supplier_gstin} · {message.invoice_count} invoice(s) · {formatMoney(message.total_tax)} tax
          </div>
          <div className="small">
            {label(MESSAGE_STATUS_LABELS, message.status)}
            {message.sent_at && ` on ${formatDate(message.sent_at)}`} ·{" "}
            {message.source === "AI" ? "Drafted by AI, checked against your data" : "Standard wording"}
            {message.edited && " · edited"}
          </div>
        </div>
        <button type="button" className="drawer__close" onClick={onClose}>
          Close
        </button>
      </header>

      {message.status === "NOT_NEEDED" && (
        <p className="notice" role="status">
          Every issue in this reminder is now resolved. You do not need to send it.
        </p>
      )}
      {message.previous_reminders.length > 0 && (
        <div className="notice" role="note">
          <strong>Reminded before:</strong>{" "}
          {message.previous_reminders.slice(0, 3).map((p, i) => (
            <span key={p.id}>
              {i > 0 && "; "}
              {formatDate(p.sent_at ?? p.created_at)} ({p.invoice_numbers.length} invoice(s), {p.period}
              {p.sent_at ? "" : ", not sent"})
            </span>
          ))}
        </div>
      )}

      <div className="tabs" role="tablist">
        {(["WHATSAPP", "EMAIL"] as const).map((c) => (
          <button
            key={c}
            type="button"
            role="tab"
            aria-selected={channel === c}
            className={`tab${channel === c ? " tab--active" : ""}`}
            onClick={() => setChannel(c)}
          >
            {c === "WHATSAPP" ? "WhatsApp" : "Email"}
          </button>
        ))}
      </div>

      {channel === "WHATSAPP" ? (
        <label className="reminder__field">
          WhatsApp message
          <textarea rows={14} maxLength={2000} value={whatsapp} onChange={(e) => setWhatsapp(e.target.value)} />
          <span className="small">{whatsapp.length} characters</span>
        </label>
      ) : (
        <>
          <label className="reminder__field">
            Subject
            <input maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
          </label>
          <label className="reminder__field">
            Email
            <textarea rows={16} maxLength={8000} value={body} onChange={(e) => setBody(e.target.value)} />
          </label>
        </>
      )}
      {message.has_full_list && (
        <p className="small">
          The message lists the {message.listed_count} invoices with the most tax. Attach the full list of{" "}
          {message.invoice_count}.
        </p>
      )}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {info && (
        <p className="good" role="status">
          {info}
        </p>
      )}

      <div className="toolbar">
        <button type="button" disabled={busy} onClick={() => void copy()}>
          Copy
        </button>
        {channel === "WHATSAPP" ? (
          <a
            className="button-link"
            href={whatsappUrl(whatsapp)}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => sent("WHATSAPP", "Opened in WhatsApp. Pick the supplier's contact there.")}
          >
            Open in WhatsApp
          </a>
        ) : (
          <a
            className="button-link"
            href={mailtoUrl(subject, body)}
            onClick={() => sent("EMAIL", "Opened in your email app. Add the supplier's address there.")}
          >
            Open in email
          </a>
        )}
        <a className="button-link button-link--secondary" href={invoiceListUrl(message.id)} download>
          Download invoice list
        </a>
        {dirty && (
          <button type="button" className="button--secondary" disabled={busy} onClick={() => void save({}, "Saved.")}>
            Save changes
          </button>
        )}
        {message.status !== "RESOLVED" && (
          <button
            type="button"
            className="button--secondary"
            disabled={busy}
            onClick={() => void save({ status: "RESOLVED" }, "Marked as resolved.")}
          >
            Supplier has fixed it
          </button>
        )}
      </div>

      <section>
        <h3>Invoices in this reminder</h3>
        <table className="table compare">
          <thead>
            <tr>
              <th>Invoice no.</th>
              <th>Date</th>
              <th>Issue</th>
              <th className="num">Tax</th>
              <th>Open</th>
            </tr>
          </thead>
          <tbody>
            {message.items.map((item) => (
              <tr key={item.row_id}>
                <td>{item.invoice_no}</td>
                <td>{item.date}</td>
                <td>{label(TYPE_LABELS, item.type)}</td>
                <td className="num">{formatMoney(item.tax)}</td>
                <td>{item.open ? "Yes" : "Resolved"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </aside>
  );
}
