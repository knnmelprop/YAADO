import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, fileUrl, unwrap, type LogFile } from "../api/client";
import { csvToTabs, fullPath } from "../clipboard";
import { formatSize } from "../format";
import { CopyButton, PathLine } from "./Copy";
import { DataTable } from "./DataTable";
import { Dialog } from "./ui";

/** Longest text shown in the page; the rest is one click away in a new tab. */
const MAX_TEXT = 200_000;

/** A file of a saved run: a figure, a table or text, and a way to open it elsewhere. */
export function FileDialog(props: { logId: string; folder: string; file: LogFile; onClose: () => void }) {
  const { logId, folder, file, onClose } = props;
  const url = fileUrl(logId, file.path);
  const name = file.path.split("/").at(-1);
  const shown = file.kind === "image" || file.kind === "table" || file.kind === "text";
  const [problem, setProblem] = useState<string | null>(null);
  const openInSystem = () => {
    setProblem(null);
    const query = { id: logId, path: file.path };
    unwrap(api.POST("/api/flightlog/open", { params: { query } })).catch((error: Error) => setProblem(error.message));
  };
  // Browsers put only PNG pictures on the clipboard.
  const copyable = file.kind === "table" || file.kind === "text" || file.path.endsWith(".png");
  const content = async () => {
    const answer = await fetch(url);
    if (!answer.ok) throw new Error(answer.statusText);
    if (file.kind === "image") return answer.blob();
    const text = await answer.text();
    return file.kind === "table" ? csvToTabs(text) : text;
  };
  return (
    <Dialog label={file.path} onClose={onClose}>
      <div className="file-head">
        <h2>{name}</h2>
        <div className="actions">
          {copyable && <CopyButton content={content} />}
          <a href={url} target="_blank" rel="noreferrer">
            {shown ? "Open in a new tab" : "Download"}
          </a>
          <button type="button" onClick={openInSystem} title="Open with the program your computer uses for this type of file">
            Open in system viewer
          </button>
          <button type="button" autoFocus onClick={onClose}>
            Close
          </button>
        </div>
      </div>
      <PathLine path={fullPath(folder, file.path)} />
      {problem && <p className="problem" role="alert">{problem}</p>}
      {!shown && <p className="hint">There is no preview for this type of file ({formatSize(file.size)}).</p>}
      {file.kind === "image" && <img src={url} alt={file.path} />}
      {file.kind === "table" && <CsvTable logId={logId} path={file.path} />}
      {file.kind === "text" && <TextFile url={url} size={file.size} />}
    </Dialog>
  );
}

function CsvTable({ logId, path }: { logId: string; path: string }) {
  const { data, error } = useQuery({
    queryKey: ["table", logId, path],
    queryFn: () => unwrap(api.GET("/api/flightlog/table", { params: { query: { id: logId, path } } })),
    staleTime: Infinity,
  });
  if (error) return <p className="problem">{error.message}</p>;
  return data ? <DataTable table={data} /> : null;
}

export function TextFile({ url, size }: { url: string; size: number }) {
  const { data, error } = useQuery({
    queryKey: ["text", url],
    queryFn: async () => (await fetch(url)).text(),
    staleTime: Infinity,
  });
  if (error) return <p className="problem">{error.message}</p>;
  if (data === undefined) return null;
  return (
    <>
      <pre tabIndex={0}>{data.slice(0, MAX_TEXT)}</pre>
      {data.length > MAX_TEXT && <p className="hint">Only the start of {formatSize(size)} is shown.</p>}
    </>
  );
}
