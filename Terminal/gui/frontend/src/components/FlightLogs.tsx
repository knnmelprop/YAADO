import { useState } from "react";
import { fileUrl, type FlightLogGroup, type LogFile } from "../api/client";
import { useFlightLogs } from "../api/queries";
import { formatRunTime, formatSize } from "../format";
import { useSession } from "../session";
import { FileDialog } from "./FileDialog";

/** Saved runs by vehicle. The open run lists its files. */
export function FlightLogs({ first }: { first?: string }) {
  const { data: groups, error } = useFlightLogs();
  if (error) return <p className="problem">{error.message}</p>;
  if (!groups) return null;
  if (groups.length === 0) return <p className="hint">No runs yet. Results of every run are saved here.</p>;
  // The vehicle at hand comes first; the other groups stay closed until needed.
  const ordered = [...groups].sort((a, b) => Number(b.vehicle === first) - Number(a.vehicle === first));
  return ordered.map((group) => <Group key={group.vehicle} group={group} open={!first || group.vehicle === first} />);
}

function Group({ group, open }: { group: FlightLogGroup; open: boolean }) {
  const { route, navigate } = useSession();
  const [file, setFile] = useState<LogFile | null>(null);
  const holdsOpenRun = group.runs.some((run) => run.id === route.log);
  return (
    <details open={open || holdsOpenRun}>
      <summary>
        {group.vehicle.replaceAll("_", " ")}
        <span>{group.runs.length}</span>
      </summary>
      <ul className="rows">
        {group.runs.map((run) => {
          const active = run.id === route.log;
          return (
            <li key={run.id}>
              <button
                type="button"
                className="row"
                aria-pressed={active}
                onClick={() => navigate({ log: active ? null : run.id })}
              >
                <span>{run.label}</span>
                <span className="mono">{formatRunTime(run.time)}</span>
              </button>
              {active && (
                <ul className="files">
                  {run.files.map((item) => (
                    <li key={item.path}>
                      <a
                        href={fileUrl(run.id, item.path)}
                        title={`${item.path}, ${formatSize(item.size)}`}
                        onClick={(event) => {
                          if (item.kind === "other" || item.kind === "surface" || event.ctrlKey || event.metaKey) return;
                          event.preventDefault();
                          setFile(item);
                        }}
                      >
                        {item.path.split("/").at(-1)}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
              {active && file && <FileDialog logId={run.id} file={file} onClose={() => setFile(null)} />}
            </li>
          );
        })}
      </ul>
    </details>
  );
}
