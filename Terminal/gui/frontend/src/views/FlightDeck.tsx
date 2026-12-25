import { useEffect, useRef, useState } from "react";
import { api, ApiError, unwrap, type RunStatus, type SolverInfo, type VehicleDetail } from "../api/client";
import { useSolvers, useVehicle } from "../api/queries";
import { Fields } from "../components/Fields";
import { FlightLogs } from "../components/FlightLogs";
import { Icon } from "../components/icons";
import { Results } from "../components/Results";
import { Head, LinkedText } from "../components/ui";
import { changedValues, serverErrors, type FormErrors, type FormOptions, type FormValues } from "../forms";
import { useSession } from "../session";
import { useKeys } from "../keys";
import { stageForm, stageRequest, type Deck, type Stage } from "./deck";
import { Pipeline } from "./Pipeline";
import { RunPanel } from "./RunPanel";
import { SolverList } from "./SolverList";

/** Solvers on the left, their form and results in the middle, saved runs on the right. */
export function FlightDeck({ deck, run }: { deck: Deck; run: RunStatus | null }) {
  const { route } = useSession();
  const { data: solvers, error } = useSolvers();
  const { data: vehicle, error: vehicleError } = useVehicle(route.vehicle);
  const problem = error ?? vehicleError;
  if (problem) return <p className="problem">{problem.message}</p>;
  if (!solvers || !vehicle) return null;
  const stage = deck.pipeline.find((item) => item.key === deck.open) ?? null;
  const solver = solvers.find((item) => item.id === (stage?.solverId ?? deck.solverId)) ?? solvers[0]!;
  return <Loaded {...{ deck, run, solvers, solver, stage, vehicle }} />;
}

function Loaded(props: {
  deck: Deck;
  run: RunStatus | null;
  solvers: SolverInfo[];
  solver: SolverInfo;
  /** Stage of the pipeline that is open for changes, instead of the solver's own form. */
  stage: Stage | null;
  vehicle: VehicleDetail;
}) {
  const { deck, run, solvers, solver, stage, vehicle } = props;
  const { route, navigate, notify } = useSession();
  const [closedRun, setClosedRun] = useState<number | null>(null);
  const [cancelledRun, setCancelledRun] = useState<number | null>(null);
  const running = run?.state === "running";
  const readiness = vehicle.solvers.find((item) => item.solver_id === solver.id);
  const ready = readiness?.ready ?? false;
  const { options, values, errors: found } = stageForm(solver, vehicle, stage?.values ?? deck.forms[solver.id]);
  const errors = { ...found, ...deck.errors };
  const valid = Object.keys(errors).length === 0;
  // The pipeline runs what its stages show on this vehicle.
  const stages = deck.pipeline.flatMap((item) => {
    const own = solvers.find((other) => other.id === item.solverId);
    return own ? [{ key: item.key, solverId: own.id, ...stageForm(own, vehicle, item.values) }] : [];
  });
  const wrongStage = stages.findIndex((item) => Object.keys(item.errors).length > 0);
  const canRunAll = stages.length > 0 && wrongStage < 0 && !running;

  // The form of another solver or stage starts at its top, wherever the results were scrolled to.
  const shown = stage ? `stage ${stage.key}` : solver.id;
  const before = useRef(shown);
  const main = useRef<HTMLElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (before.current === shown) return;
    before.current = shown;
    if (scroll.current) scroll.current.scrollTop = 0;
    main.current?.firstElementChild?.scrollIntoView?.({ block: "nearest" });
  }, [shown]);

  const start = async (stages: { key?: number; solverId: string; values: FormValues }[]) => {
    try {
      const body = { vehicle_id: vehicle.id, stages: stages.map((s) => stageRequest(s.solverId, s.values)) };
      await unwrap(api.POST("/api/run", { body }));
      setClosedRun(null);
      navigate({ log: null });
    } catch (error) {
      const refused = error as ApiError;
      // Marks the refused values where the user can correct them: in the form of their stage.
      const index = stages.findIndex((_, at) => refused.fields.some(({ path }) => path[0] === "stages" && path[1] === at));
      if (index >= 0) {
        const { key } = stages[index]!;
        if (key !== undefined) deck.openStage(key);
        deck.setErrors(serverErrors(refused.fields, ["stages", index, "params"]));
      }
      notify(refused.message);
    }
  };
  const runOne = () => start([{ solverId: solver.id, values }]);
  const addStage = () => deck.stage(solver.id, values);
  const closeStage = () => deck.openStage(null);
  const removeStage = () => stage && deck.unstage(stage.key);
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
    a: () => ready && valid && !stage && addStage(),
    x: () => canRunAll && void start(stages),
    c: deck.clear,
    k: () => running && void cancel(),
    Delete: removeStage,
    Backspace: removeStage,
    Escape: () => stage && closeStage(),
  });

  // A single finished run needs no list of stages: its results say it all.
  const quiet = run?.state === "finished" && run.stages.length === 1 && !run.stages[0]!.warnings?.length;
  const showRun = run !== null && (running || (!quiet && run.id !== closedRun));
  return (
    <div className="columns three">
      <aside>
        <Head title="Available solvers" />
        <SolverList solvers={solvers} vehicle={vehicle} selected={stage ? undefined : solver.id} onSelect={deck.select} />
      </aside>
      <main ref={main}>
        <Head title={<><Icon names={[solver.id, solver.discipline]} />{solver.name}{stage && <span className="light">Stage {deck.pipeline.indexOf(stage) + 1} of the pipeline</span>}</>}>
          {stage ? (
            <button type="button" onClick={closeStage} title="Close this stage (Esc)">Done</button>
          ) : (
            <button type="button" disabled={!ready || !valid} onClick={addStage} title="Add to pipeline (a)">Add to pipeline</button>
          )}
          <button type="button" className="primary" disabled={!ready || !valid || running} onClick={runOne}
            title={stage ? "Run only this stage (r)" : "Run (r)"}>
            {running ? "Running" : stage ? "Run stage" : "Run"}
          </button>
        </Head>
        <div ref={scroll} className="scroll">
          {!ready && readiness && <p className="problem"><LinkedText text={readiness.message} /></p>}
          <p className="hint">{solver.description}</p>
          <Parameters key={shown} solver={solver} values={values} errors={errors} options={options}
            onChange={(next) => (stage ? deck.editStage(stage.key, next) : deck.edit(solver.id, next))} />
          {showRun && <RunPanel run={run} cancelling={run.cancelling || run.id === cancelledRun} onCancel={cancel} onClose={() => setClosedRun(run.id)} />}
          {!running && route.log && <Results logId={route.log} />}
          {!showRun && !route.log && (
            <>
              <Head title="Results" />
              <p className="hint">Run the solver to see its results here, or open a saved run from the FlightLogs history.</p>
            </>
          )}
        </div>
        <section className="dock" aria-label="Analysis pipeline">
          <Head title={<>Analysis pipeline <span className="light">{stages.length === 0 ? "Add solvers to run them one after another" : "Click a stage to change its values"}</span></>}>
            <button type="button" onClick={deck.clear} disabled={deck.pipeline.length === 0} title="Clear (c)">Clear</button>
            <button type="button" onClick={() => start(stages)} disabled={!canRunAll}
              title={wrongStage < 0 ? "Run pipeline (x)" : `Stage ${wrongStage + 1} has a wrong value`}>
              Run pipeline
            </button>
          </Head>
          {deck.pipeline.length > 0 && (
            <Pipeline stages={deck.pipeline} open={stage?.key ?? null} solvers={solvers} vehicle={vehicle}
              onOpen={deck.openStage} onRemove={deck.unstage} />
          )}
        </section>
      </main>
      <aside>
        <Head title="FlightLogs history" />
        <FlightLogs first={vehicle.config.name} />
      </aside>
    </div>
  );
}

const SHORT = 6;

function Parameters(props: {
  solver: SolverInfo;
  values: FormValues;
  errors: FormErrors;
  options: FormOptions;
  onChange: (values: FormValues) => void;
}) {
  const { solver, values, errors, options, onChange } = props;
  const hidden = solver.parameters.slice(SHORT);
  // Neither a changed value nor a problem may hide behind the button.
  const [all, setAll] = useState(() => changedValues(hidden, values, options).length > 0);
  const hiddenProblem = hidden.some((field) => errors[field.name]);
  useEffect(() => {
    if (hiddenProblem) setAll(true);
  }, [hiddenProblem]);
  const fold = hidden.length > 1;
  const shown = fold && !all ? solver.parameters.slice(0, SHORT) : solver.parameters;
  if (solver.parameters.length === 0) return <p className="hint">This solver has no parameters.</p>;
  return (
    <form className="parameters" onSubmit={(event) => event.preventDefault()}>
      <Fields fields={shown} values={values} errors={errors} options={options} onChange={onChange} />
      {fold && (
        <button type="button" className="link" onClick={() => setAll(!all)}>
          {all ? "Fewer parameters" : `${hidden.length} more parameters`}
        </button>
      )}
    </form>
  );
}
