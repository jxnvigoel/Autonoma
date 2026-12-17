import React, { useState } from "react";
import { CheckCircle2, Download, Loader2, PackageCheck } from "lucide-react";
import { ProjectZipStatus, apiDownloadProjectZip, apiUpdateProjectZip } from "../../lib/engine";

interface ZipPanelProps {
  sessionId: string;
  status: ProjectZipStatus;
  /** Open tabs with edits that are not saved yet. */
  unsaved: number;
  onSaveAll: () => Promise<void>;
  onStatus: (status: ProjectZipStatus) => void;
}

const LABEL = { new: "New", edited: "Edited", deleted: "Deleted" } as const;
const files = (n: number) => `${n} ${n === 1 ? "file" : "files"}`;

/** Whether the client's zip matches the files on this page, and one button that makes it match and downloads it. */
export const ZipPanel: React.FC<ZipPanelProps> = ({ sessionId, status, unsaved, onSaveAll, onStatus }) => {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { zip, changes } = status;
  const current = status.in_sync && unsaved === 0;

  const get = async () => {
    setError(null);
    try {
      let name = zip?.name;
      if (!current) {
        setBusy("Updating and testing the zip...");
        await onSaveAll();
        const next = await apiUpdateProjectZip(sessionId);
        onStatus(next);
        name = next.zip?.name;
      }
      setBusy("Downloading...");
      const url = URL.createObjectURL(await apiDownloadProjectZip(sessionId));
      const a = document.createElement("a");
      a.href = url;
      a.download = name ?? "app.zip";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="border-t border-brand-border p-2.5 space-y-2 text-[11px] shrink-0">
      <div className="flex items-center gap-1.5 font-semibold text-brand-headline">
        {current ? (
          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
        ) : (
          <PackageCheck className="w-3.5 h-3.5 text-amber-500 shrink-0" />
        )}
        <span role="status">
          {!zip
            ? "No zip made yet"
            : current
            ? "Zip matches your code"
            : changes.length
            ? `${files(changes.length)} changed since the zip`
            : `${files(unsaved)} not saved yet`}
        </span>
      </div>
      {zip && changes.length > 0 && (
        <ul className="max-h-24 overflow-y-auto space-y-0.5 font-mono text-[10px] text-brand-body">
          {changes.map((c) => (
            <li key={c.path} className="truncate" title={c.path}>
              <span className="font-sans font-semibold">{LABEL[c.status]}</span> {c.path}
            </li>
          ))}
        </ul>
      )}
      {zip && (
        <p className="text-brand-body truncate" title={zip.path}>
          {zip.name}
        </p>
      )}
      {current && zip?.tests && !zip.tests.passed && (
        <p className="text-amber-700 dark:text-amber-300">The app starts, but its tests fail: {zip.tests.summary}</p>
      )}
      {error && <p className="text-rose-600 dark:text-rose-300 max-h-24 overflow-y-auto break-words">{error}</p>}
      <button
        type="button"
        onClick={get}
        disabled={busy !== null || status.building || status.updating}
        className="w-full flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
      >
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
        {busy ?? (status.building ? "Agents are building" : current ? "Download zip" : zip ? "Update and download zip" : "Make and download zip")}
      </button>
    </div>
  );
};

export default ZipPanel;
