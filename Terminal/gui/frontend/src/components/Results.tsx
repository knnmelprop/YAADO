import { useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { api, fileUrl, unwrap, type FlightLogDetail, type LogFile, type Metric } from "../api/client";
import { useFlightLog, useSurface } from "../api/queries";
import { metricsText, tableText } from "../clipboard";
import { formatNumber, formatRunTime, scaleFor } from "../format";
import SweepView, { OutlineView, Readout } from "../plots/SweepView";
import { colorAt, colorRange, surfaceParts } from "../scene/parts";
import { useSession } from "../session";
import { CopyButton, PathLine } from "./Copy";
import { DataTable } from "./DataTable";
import { FileDialog, TextFile } from "./FileDialog";
import { ConfirmDialog, Head } from "./ui";

const Viewer = lazy(() => import("../scene/Viewer"));

/** Results of a saved run: sweep with slider, numbers, tables, meshes and figures. */
export function Results({ logId }: { logId: string }) {
  const { data, error } = useFlightLog(logId);
  if (error) return <p className="problem">{error.message}</p>;
  if (!data) return <p className="hint">Loading results</p>;
  return <Detail key={logId} detail={data} />;
}

const HEADLINES = 6;

function Detail({ detail }: { detail: FlightLogDetail }) {
  const { summary } = detail;
  const metrics = detail.metrics ?? [];
  const sweeps = (detail.series ?? []).filter((series) => series.x !== null);
  const outlines = (detail.series ?? []).filter((series) => series.x === null);
  const [chosen, setChosen] = useState(0);
  const sweep = sweeps[chosen];
  const surfaces = summary.files.filter((file) => file.kind === "surface");
  const log = summary.files.find((file) => file.path === "execution.log");
  const images = summary.files.filter((file) => file.kind === "image");
  // Without a sweep, the main results take the place of its readouts.
  const headline = sweep ? [] : metrics.filter((metric) => metric.headline).slice(0, HEADLINES);
  const listed = metrics.filter((metric) => !headline.includes(metric));
  const top = useRef<HTMLDivElement>(null);
  useEffect(() => top.current?.scrollIntoView?.(), []);
  return (
    <div ref={top} className="results">
      <Head title={<>{summary.label} <span className="mono light">{formatRunTime(summary.time)}</span></>}>
        <LogActions id={summary.id} />
      </Head>
      <PathLine path={summary.folder} />
      {detail.problem && <p className="problem">{detail.problem}</p>}
      {detail.problem && log && <TextFile url={fileUrl(summary.id, log.path)} size={log.size} />}
      {sweeps.length > 1 && (
        <div className="choices" role="group" aria-label="Data">
          {sweeps.map((series, index) => (
            <button key={series.name} type="button" aria-pressed={index === chosen} onClick={() => setChosen(index)}>
              {series.label}
            </button>
          ))}
        </div>
      )}
      {sweep && <SweepView key={sweep.name} series={sweep} metrics={metrics} />}
      {headline.length > 0 && (
        <div className="readouts">
          {headline.map((metric) => {
            const scale = scaleFor(metric.unit, metric.value ?? 0);
            const value = metric.value === null || metric.value === undefined ? null : metric.value / scale.scale;
            return <Readout key={metric.name} label={metric.label} value={formatNumber(value)} unit={scale.unit} />;
          })}
        </div>
      )}
      {surfaces.length > 0 && <Surfaces logId={summary.id} files={surfaces} all={summary.files} />}
      {listed.length > 0 && <Metrics metrics={listed} />}
      {(detail.records ?? []).map((table, index) => (
        <section key={index}>
          <h3>{table.label} <CopyButton content={tableText(table)} /></h3>
          <DataTable table={table} />
        </section>
      ))}
      {outlines.map((series) => (
        <section key={series.name}>
          <h3>{series.label}</h3>
          <OutlineView series={series} />
        </section>
      ))}
      {(detail.notes ?? []).map((group, index) => (
        <section key={index}>
          <h3>{group.label}</h3>
          <ul className="notes">
            {group.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>
      ))}
      {images.length > 0 && <Figures logId={summary.id} folder={summary.folder} images={images} />}
    </div>
  );
}

function LogActions({ id }: { id: string }) {
  const client = useQueryClient();
  const { navigate, notify } = useSession();
  const [asking, setAsking] = useState(false);
  const query = { params: { query: { id } } };
  const open = () => unwrap(api.POST("/api/flightlog/open", query)).catch((e: Error) => notify(e.message));
  const remove = () =>
    unwrap(api.DELETE("/api/flightlog", query)).then(
      () => {
        navigate({ log: null });
        return client.invalidateQueries({ queryKey: ["flightlogs"] });
      },
      (e: Error) => notify(e.message),
    );
  return (
    <>
      <button type="button" className="link" onClick={open}>Open folder</button>
      <button type="button" className="link" onClick={() => setAsking(true)}>Delete</button>
      {asking && (
        <ConfirmDialog
          title="Delete this run?"
          text={`This deletes FlightLogs/${id} with its results, figures and logs. It cannot be undone.`}
          action="Delete"
          confirm={remove}
          onClose={() => setAsking(false)}
        />
      )}
    </>
  );
}

const SHORT = 8;

function Metrics({ metrics }: { metrics: Metric[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? metrics : metrics.slice(0, SHORT);
  return (
    <section>
      <h3>Results <CopyButton content={metricsText(metrics)} /></h3>
      <dl className="metrics">
        {shown.map((metric) => (
          <div key={metric.name}>
            <dt>{metric.label}</dt>
            <dd>
              <MetricValue metric={metric} />
            </dd>
          </div>
        ))}
      </dl>
      {metrics.length > SHORT && (
        <button type="button" className="link" onClick={() => setAll(!all)}>
          {all ? "Fewer results" : `${metrics.length - SHORT} more results`}
        </button>
      )}
    </section>
  );
}

function MetricValue({ metric }: { metric: Metric }) {
  const { value } = metric;
  if (value === null || value === undefined) return "n/a";
  const { scale, unit } = scaleFor(metric.unit, value);
  return (
    <>
      {formatNumber(value / scale)} <span>{unit}</span>
    </>
  );
}

function Figures({ logId, folder, images }: { logId: string; folder: string; images: LogFile[] }) {
  const [open, setOpen] = useState<LogFile | null>(null);
  return (
    <section>
      <h3>Figures</h3>
      <div className="figures">
        {images.map((image) => (
          <button key={image.path} type="button" onClick={() => setOpen(image)} title="Enlarge">
            <img src={fileUrl(logId, image.path)} alt={image.path.split("/").at(-1)} loading="lazy" />
          </button>
        ))}
      </div>
      {open && <FileDialog logId={logId} folder={folder} file={open} onClose={() => setOpen(null)} />}
    </section>
  );
}

/** SU2 writes the surface of case `x` to `surface_x.vtu`. */
export const SOLUTION = /(?:^|\/)surface_(.+)\.vtu$/;

/** `su2_mach2p00_aoam4p00` is Mach 2 at -4 degrees. */
export function caseName(stem: string): string {
  const match = /mach(\d+)p(\d+)_aoa(m?)(\d+)p(\d+)/.exec(stem);
  if (!match) return stem.replaceAll("_", " ");
  const [, mach, machDigits, minus, angle, angleDigits] = match;
  return `Mach ${Number(`${mach}.${machDigits}`)}, ${minus ? "-" : ""}${Number(`${angle}.${angleDigits}`)} deg`;
}

function Surfaces({ logId, files, all }: { logId: string; files: LogFile[]; all: LogFile[] }) {
  const mesh = files.find((file) => file.path.endsWith(".su2")) ?? files[0]!;
  const solutions = mesh.path.endsWith(".su2") ? all.filter((file) => SOLUTION.test(file.path)) : [];
  const [solution, setSolution] = useState<string | null>(solutions[0]?.path ?? null);
  const [field, setField] = useState<string | null>(null);
  const { data, error, isFetching } = useSurface(logId, mesh.path, solution);
  const fields = data?.fields ?? [];
  const active = fields.find((item) => item.name === field) ?? fields[0];
  const parts = useMemo(() => (data ? surfaceParts(data, active?.name ?? null) : []), [data, active?.name]);
  const range = useMemo(() => (active ? colorRange(active.values) : null), [active]);
  return (
    <section>
      <h3>{solutions.length > 0 ? "Flow on the surface" : "Surface mesh"}</h3>
      {solutions.length > 0 && (
        <div className="surface-controls">
          <label>
            Case{" "}
            <select value={solution ?? ""} onChange={(event) => setSolution(event.target.value)}>
              {solutions.map((file) => (
                <option key={file.path} value={file.path}>
                  {caseName(SOLUTION.exec(file.path)![1]!)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Color{" "}
            <select value={active?.name ?? ""} onChange={(event) => setField(event.target.value)}>
              {fields.map((item) => (
                <option key={item.name} value={item.name}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {error && <p className="problem">{error.message}</p>}
      <div className="stage" aria-busy={isFetching}>
        {data && (
          <Suspense fallback={null}>
            <Viewer label="Surface mesh of the vehicle" parts={parts} />
          </Suspense>
        )}
      </div>
      {range && active && (
        <div className="legend">
          <span>{formatNumber(range[0])}</span>
          <div style={{ background: `linear-gradient(90deg, ${LEGEND_STOPS})` }} />
          <span>{formatNumber(range[1])}</span>
          <span className="legend-name">{active.label}</span>
        </div>
      )}
      {data && <p className="hint">{formatNumber(data.triangles.length / 3)} triangles from {mesh.path.split("/").at(-1)}</p>}
    </section>
  );
}

const LEGEND_STOPS = Array.from({ length: 9 }, (_, i) => `rgb(${colorAt(i / 8).join(" ")})`).join(", ");
