import { useRef, useState, type DragEvent } from "react";

import { ApiError } from "../api/client";

interface Props {
  title: string;
  hint: string;
  accept: string;
  onFile: (file: File) => Promise<unknown>;
}

/** Drop a file or click to choose one. Server errors (wrong slot, unsafe file...) show here. */
export function DropZone({ title, hint, accept, onFile }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handle(file: File | undefined) {
    if (!file || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onFile(file);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed. Try again.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    void handle(event.dataTransfer.files[0]);
  }

  return (
    <div
      className={`dropzone${dragging ? " dropzone--active" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
    >
      <h3>{title}</h3>
      <p className="muted">{hint}</p>
      <button type="button" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? "Uploading…" : "Choose file"}
      </button>
      <input
        ref={input}
        type="file"
        accept={accept}
        hidden
        aria-label={`${title} file`}
        onChange={(e) => void handle(e.target.files?.[0])}
      />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
