import type { SolverInfo, VehicleDetail } from "../api/client";
import { midSentence } from "../format";
import { changedValues } from "../forms";
import { stageForm, type Stage } from "./deck";

/** The stages in the order they run. Each one says what differs from the solver's defaults, and opens its form. */
export function Pipeline(props: {
  stages: Stage[];
  open: number | null;
  solvers: SolverInfo[];
  vehicle: VehicleDetail;
  onOpen: (key: number) => void;
  onRemove: (key: number) => void;
}) {
  const { stages, open, solvers, vehicle, onOpen, onRemove } = props;
  return (
    <ol className="pipeline">
      {stages.map((stage, index) => {
        const solver = solvers.find((item) => item.id === stage.solverId);
        if (!solver) return null;
        const { values, errors, options } = stageForm(solver, vehicle, stage.values);
        const ready = vehicle.solvers.find((item) => item.solver_id === solver.id)?.ready;
        const wrong = solver.parameters.find((field) => errors[field.name]);
        const problem = !ready ? "Cannot run on this vehicle" : wrong && `${wrong.label}: ${midSentence(errors[wrong.name]!)}`;
        const changes = changedValues(solver.parameters, values, options).map((change) => change.text).join(", ");
        return (
          <li key={stage.key}>
            <button type="button" className="step" aria-pressed={stage.key === open} onClick={() => onOpen(stage.key)}
              title={problem || changes || "Default values. Click to change them."}>
              <span className="mono">{index + 1}</span>
              <span>
                {solver.name}
                {problem ? <small className="wrong">{problem}</small> : changes && <small>{changes}</small>}
              </span>
            </button>
            <button type="button" className="remove" aria-label={`Remove ${solver.name}`} title="Remove" onClick={() => onRemove(stage.key)}>
              <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" /></svg>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
