import { useQuery } from "@tanstack/react-query";
import { api, fileUrl, unwrap, type LogFile } from "../api/client";
import { formatSize } from "../format";
import { DataTable } from "./DataTable";
import { Dialog } from "./ui";

/** Longest text shown in the page; the rest is one click away in a new tab. */
const MAX_TEXT = 200_000;

/** A file of a saved run: a figure, a table or text. */
export function FileDialog({ logId, file, onClose }: { logId: string; file: LogFile; onClose: () => void }) {
  const url = fileUrl(logId, file.path);
  return (
    <Dialog label={file.path} onClose={onClose}>
      <div className="file-head">
        <h2>{file.path.split("/").at(-1)}</h2>
        <div className="actions">
          <a href={url} target="_blank" rel="noreferrer">
            Open in a new tab
          </a>
          <button type="button" autoFocus onClick={onClose}>
            Close
          </button>
        </div>
      </div>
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
