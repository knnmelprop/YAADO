import { useMemo } from "react";
import type { SolverInfo, VehicleDetail } from "../api/client";
import { HoverCard } from "../components/HoverCard";
import { Icon } from "../components/icons";
import { shortReason } from "../components/ui";

const HEADLINES = 4;

/** All solvers by discipline. One that cannot run on the vehicle is grayed out and says why. */
export function SolverList(props: {
  solvers: SolverInfo[];
  vehicle: VehicleDetail;
  selected?: string;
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
          const problem = readiness?.ready ? null : shortReason(readiness?.message ?? "");
          return (
            <HoverCard key={solver.id} card={<SolverCard solver={solver} problem={problem} />}>
              <button type="button" className={problem === null ? "row" : "row off"}
                aria-pressed={selected === undefined ? undefined : solver.id === selected} onClick={() => onSelect(solver.id)}>
                <span className="named">
                  <Icon names={[solver.id, solver.discipline]} />
                  <span>{solver.name}</span>
                </span>
              </button>
            </HoverCard>
          );
        })}
      </ul>
    </details>
  ));
}

function SolverCard({ solver, problem }: { solver: SolverInfo; problem: string | null }) {
  const outputs = solver.headline.slice(0, HEADLINES).map((item) => item.label);
  return (
    <>
      <h3>{solver.name}</h3>
      {problem && <p className="problem">Cannot run on this vehicle: {problem}</p>}
      <p>{solver.description}</p>
      <dl>
        {outputs.length > 0 && <><dt>Results</dt><dd>{outputs.join(", ")}</dd></>}
        {solver.required_components && <><dt>Needs</dt><dd>{solver.required_components}</dd></>}
        <dt>Fidelity</dt><dd>Level {solver.fidelity} of 3</dd>
      </dl>
    </>
  );
}

function groupByDiscipline(solvers: SolverInfo[]): Map<string, SolverInfo[]> {
  const groups = new Map<string, SolverInfo[]>();
  for (const solver of solvers) groups.set(solver.discipline, [...(groups.get(solver.discipline) ?? []), solver]);
  return groups;
}

function sentenceCase(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1).toLowerCase();
}
