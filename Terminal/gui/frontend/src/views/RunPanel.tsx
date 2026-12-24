import { useEffect, useRef, useState } from "react";
import type { RunStatus, StageStatus } from "../api/client";
import { CopyButton } from "../components/Copy";
import { Head, LinkedText } from "../components/ui";
import { formatDuration } from "../format";
import { useSession } from "../session";

const STATES: Record<StageStatus["state"], string> = {
  waiting: "Waiting",
  running: "Running",
  finished: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
  skipped: "Skipped",
};

/** Progress of the run, and afterwards what became of its stages. */
export function RunPanel(props: { run: RunStatus; cancelling: boolean; onCancel: () => void; onClose: () => void }) {
  const { run, cancelling, onCancel, onClose } = props;
  const { route, navigate } = useSession();
  const running = run.state === "running";
  const now = useClock(running);
  const log = useRef<HTMLPreElement>(null);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [run.log]);
  const top = useRef<HTMLElement>(null);
  useEffect(() => top.current?.scrollIntoView?.(), []);
  const title = running ? (cancelling ? "Cancelling" : "Running") : `Run ${run.state}`;
  return (
    <section ref={top} className="run" aria-label="Run">
      <Head title={<>{title} <span className="light">{run.vehicle.replaceAll("_", " ")}</span></>}>
        {(run.log ?? []).length > 0 && <CopyButton content={run.log!.join("\n")} label="Copy log" />}
        {running ? (
          <button type="button" onClick={onCancel} disabled={cancelling} title="Cancel (k)">Cancel</button>
        ) : (
          <button type="button" className="link" onClick={onClose}>Close</button>
        )}
      </Head>
      {running && <div className="busy" role="progressbar" aria-label="A solver is running" />}
      <ol className="stages">
        {run.stages.map((stage, index) => (
          <li key={index} data-state={stage.state}>
            <div>
              {stage.log_id && stage.log_id !== route.log ? (
                <button type="button" className="link" onClick={() => navigate({ log: stage.log_id! })}>{stage.name}</button>
              ) : (
                stage.name
              )}
              {stage.error && <p className="problem"><LinkedText text={stage.error} /> <CopyButton content={stage.error} label="Copy message" /></p>}
              {(stage.warnings ?? []).map((warning) => (
                <p key={warning} className="hint">{warning}</p>
              ))}
            </div>
            <span>{STATES[stage.state]}</span>
            <span className="mono">{elapsed(stage, now)}</span>
          </li>
        ))}
      </ol>
      {running && (run.log ?? []).length > 0 && (
        <pre ref={log} tabIndex={0} aria-label="Solver log">{(run.log ?? []).map(shorten).join("\n")}</pre>
      )}
    </section>
  );
}

/** Seconds since the epoch, renewed while something is running. */
function useClock(active: boolean): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!active) return;
    setNow(Date.now() / 1000);
    const timer = setInterval(() => setNow(Date.now() / 1000), 100);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

function elapsed(stage: StageStatus, now: number): string {
  if (!stage.started_at) return "";
  return formatDuration(Math.max(0, (stage.finished_at ?? now) - stage.started_at));
}

/** `2026-12-24 10:04:11,123 [INFO] [YAADO.x.y]: text` without the date and the logger. */
function shorten(line: string): string {
  return line.replace(/^\S+ (\d\d:\d\d:\d\d),\d+ \[(\w+)\] \[[^\]]*\]: /, (_, time, level) =>
    level === "INFO" ? `${time}  ` : `${time}  ${level} `,
  );
}
