import { useEffect, useMemo, useState } from "react";
import { api, ApiError, unwrap, type RunStatus, type SolverInfo, type VehicleDetail } from "../api/client";
import { useSolvers, useVehicle } from "../api/queries";
import { Fields } from "../components/Fields";
import { FlightLogs } from "../components/FlightLogs";
import { Results } from "../components/Results";
import { Head, LinkedText } from "../components/ui";
import { serverErrors, type FormValues } from "../forms";
import { useSession } from "../session";
import { useKeys } from "../keys";
import { currentForm, stageRequest, type Deck } from "./deck";
import { RunPanel } from "./RunPanel";
import { VehicleStage } from "./VehicleStage";

/** Solvers on the left, their form and results in the middle, saved runs on the right. */
export function FlightDeck({ deck, run }: { deck: Deck; run: RunStatus | null }) {
  const { route } = useSession();
  const { data: solvers, error } = useSolvers();
  const { data: vehicle, error: vehicleError } = useVehicle(route.vehicle);
  const problem = error ?? vehicleError;
  if (problem) return <p className="problem">{problem.message}</p>;
  if (!solvers || !vehicle) return null;
  const solver = solvers.find((item) => item.id === deck.solverId) ?? solvers[0]!;
  return <Loaded {...{ deck, run, solvers, solver, vehicle }} />;
}

function Loaded(props: {
  deck: Deck;
  run: RunStatus | null;
  solvers: SolverInfo[];
  solver: SolverInfo;
  vehicle: VehicleDetail;
}) {
  const { deck, run, solvers, solver, vehicle } = props;
  const { route, navigate, notify } = useSession();
  const [closedRun, setClosedRun] = useState<number | null>(null);
  const [cancelledRun, setCancelledRun] = useState<number | null>(null);
  const running = run?.state === "running";
  const readiness = vehicle.solvers.find((item) => item.solver_id === solver.id);
  const ready = readiness?.ready ?? false;
  const form = currentForm(deck, solver, vehicle);
  const valid = Object.keys(form.errors).length === 0;

  const start = async (stages: { solverId: string; values: FormValues }[]) => {
    try {
      const body = { vehicle_id: vehicle.id, stages: stages.map((s) => stageRequest(s.solverId, s.values)) };
      await unwrap(api.POST("/api/run", { body }));
      setClosedRun(null);
      navigate({ log: null });
    } catch (error) {
      const refused = error as ApiError;
      if (stages.length === 1) deck.setErrors(serverErrors(refused.fields, ["stages", 0, "params"]));
      notify(refused.message);
    }
  };
  const runOne = () => start([{ solverId: solver.id, values: form.values }]);
  const addStage = () => deck.stage(solver.id, form.values);
  const cancel = () => {
    // A busy solver can hold up the server's answer; the click must show at once.
    setCancelledRun(run?.id ?? null);
    return unwrap(api.POST("/api/run/cancel")).catch((e: Error) => {
      setCancelledRun(null);
      notify(e.message);
    });
  };

  useKeys({
    r: () => ready && valid && !running && void runOne(),
    a: () => ready && valid && addStage(),
    x: () => deck.pipeline.length > 0 && !running && void start(deck.pipeline),
    c: deck.clear,
    k: () => running && void cancel(),
  });

  // A single finished run needs no list of stages: its results say it all.
  const quiet = run?.state === "finished" && run.stages.length === 1 && !run.stages[0]!.warnings?.length;
  const showRun = run !== null && (running || (!quiet && run.id !== closedRun));
  const name = (id: string) => solvers.find((item) => item.id === id)?.name ?? id;
  return (
    <div className="columns three">
      <aside>
        <Head title="Available solvers" />
        <Catalog solvers={solvers} vehicle={vehicle} selected={solver.id} onSelect={deck.select} />
      </aside>
      <main>
        <Head title={solver.name}>
          <button type="button" disabled={!ready || !valid} onClick={addStage} title="Add to pipeline (a)">
            Add to pipeline
          </button>
          <button type="button" className="primary" disabled={!ready || !valid || running} onClick={runOne} title="Run (r)">
            {running ? "Running" : "Run"}
          </button>
        </Head>
        {!ready && readiness && <p className="problem"><LinkedText text={readiness.message} /></p>}
        <div className="inspector">
          <VehicleStage vehicle={vehicle} />
          <Parameters key={solver.id} solver={solver} form={form} onChange={(values) => deck.edit(solver.id, values)} />
        </div>
        <p className="hint">{solver.description}</p>
        {showRun && <RunPanel run={run} cancelling={run.cancelling || run.id === cancelledRun} onCancel={cancel} onClose={() => setClosedRun(run.id)} />}
        {!running && route.log && <Results logId={route.log} />}
        <Head title="Analysis pipeline">
          <button type="button" onClick={deck.clear} disabled={deck.pipeline.length === 0} title="Clear (c)">Clear</button>
          <button type="button" onClick={() => start(deck.pipeline)} disabled={deck.pipeline.length === 0 || running} title="Run pipeline (x)">
            Run pipeline
          </button>
        </Head>
        {deck.pipeline.length === 0 ? (
          <p className="hint">Add solvers to run them one after another.</p>
        ) : (
          <ol className="pipeline">
            {deck.pipeline.map((stage, index) => (
              <li key={stage.key}>
                <span className="mono">{index + 1}</span>
                {name(stage.solverId)}
                <button type="button" aria-label={`Remove ${name(stage.solverId)}`} title="Remove" onClick={() => deck.unstage(stage.key)}>
                  <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" /></svg>
                </button>
              </li>
            ))}
          </ol>
        )}
      </main>
      <aside>
        <Head title="FlightLogs history" />
        <FlightLogs first={vehicle.config.name} />
      </aside>
    </div>
  );
}

function Catalog(props: {
  solvers: SolverInfo[];
  vehicle: VehicleDetail;
  selected: string;
  onSelect: (id: string) => void;
}) {
  const { solvers, vehicle, selected, onSelect } = props;
  const groups = useMemo(() => groupByDiscipline(solvers), [solvers]);
  return [...groups].map(([discipline, members]) => (
    <details key={discipline} open>
      <summary>
        {sentenceCase(discipline)}
        <span>{members.length}</span>
      </summary>
      <ul className="rows">
        {members.map((solver) => {
          const readiness = vehicle.solvers.find((item) => item.solver_id === solver.id);
          return (
            <li key={solver.id}>
              <button
                type="button"
                className={readiness?.ready ? "row" : "row off"}
                aria-pressed={solver.id === selected}
                title={solver.description}
                onClick={() => onSelect(solver.id)}
              >
                <span>
                  {solver.name}
                  {!readiness?.ready && <small>{shortReason(readiness?.message ?? "")}</small>}
                </span>
                <span className="mono" title={`Fidelity level ${solver.fidelity}`}>L{solver.fidelity}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </details>
  ));
}

function groupByDiscipline(solvers: SolverInfo[]): Map<string, SolverInfo[]> {
  const groups = new Map<string, SolverInfo[]>();
  for (const solver of solvers) groups.set(solver.discipline, [...(groups.get(solver.discipline) ?? []), solver]);
  return groups;
}

function sentenceCase(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1).toLowerCase();
}

/** First sentence of a readiness message, without its address. */
function shortReason(message: string): string {
  return message.split(/\.\s|\. |: http/)[0]!.replace(/https?:\S+/, "").slice(0, 90);
}

const SHORT = 5;

function Parameters(props: {
  solver: SolverInfo;
  form: ReturnType<typeof currentForm>;
  onChange: (values: FormValues) => void;
}) {
  const { solver, form, onChange } = props;
  const [all, setAll] = useState(false);
  const hidden = solver.parameters.slice(SHORT);
  // A problem must not hide behind the button.
  const hiddenProblem = hidden.some((field) => form.errors[field.name]);
  useEffect(() => {
    if (hiddenProblem) setAll(true);
  }, [hiddenProblem]);
  const fold = hidden.length > 1;
  const shown = fold && !all ? solver.parameters.slice(0, SHORT) : solver.parameters;
  if (solver.parameters.length === 0) return <p className="hint">This solver has no parameters.</p>;
  return (
    <form className="parameters" onSubmit={(event) => event.preventDefault()}>
      <Fields fields={shown} values={form.values} errors={form.errors} options={form.options} onChange={onChange} />
      {fold && (
        <button type="button" className="link" onClick={() => setAll(!all)}>
          {all ? "Fewer parameters" : `${hidden.length} more parameters`}
        </button>
      )}
    </form>
  );
}
