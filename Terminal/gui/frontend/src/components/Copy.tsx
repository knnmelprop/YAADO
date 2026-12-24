import { useEffect, useState } from "react";

const SHOWN_MS = 1600;

/** Put text or a picture on the clipboard, and say whether that worked. */
export function CopyButton(props: { content: string | (() => Promise<string | Blob>); label?: string; className?: string }) {
  const { content, label = "Copy", className = "link" } = props;
  const [outcome, setOutcome] = useState<string | null>(null);
  useEffect(() => {
    if (!outcome) return;
    const timer = setTimeout(() => setOutcome(null), SHOWN_MS);
    return () => clearTimeout(timer);
  }, [outcome]);
  const copy = async () => {
    const value = typeof content === "string" ? content : await content();
    if (typeof value === "string") await navigator.clipboard.writeText(value);
    else await navigator.clipboard.write([new ClipboardItem({ [value.type]: value })]);
  };
  return (
    <button type="button" className={className} aria-live="polite"
      onClick={() => void copy().then(() => setOutcome("Copied"), () => setOutcome("Copying failed"))}>
      {outcome ?? label}
    </button>
  );
}

/** Where a file or folder is on this computer. */
export function PathLine({ path }: { path: string }) {
  return (
    <p className="path">
      <span className="mono">{path}</span>
      <CopyButton content={path} label="Copy path" />
    </p>
  );
}
