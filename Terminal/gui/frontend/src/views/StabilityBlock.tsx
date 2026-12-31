import { avlFilesUrl, type VehicleDetail } from "../api/client";
import { AVL, useStability } from "../api/queries";
import { LinkedText } from "../components/ui";
import { formatNumber } from "../format";

interface Row {
  label: string;
  value: string;
  hint: string;
  /** The vehicle does not come back by itself from a disturbance. */
  unstable?: boolean;
}

/** What AVL says about the vehicle in the drawing, like the title block of an engineering drawing. */
export function StabilityBlock({ vehicle, onRun }: { vehicle: VehicleDetail; onRun: () => void }) {
  const { data, error, isFetching, isPlaceholderData } = useStability(vehicle);
  const readiness = vehicle.solvers.find((item) => item.solver_id === AVL);
  const ready = readiness?.ready ?? false;
  const problem = !ready ? readiness?.message : error?.message;
  const rows: Row[] = [];
  if (data && !problem) {
    const { cg, neutral_point: np, static_margin: margin, yaw_beta: yaw, roll_beta: roll } = data;
    const winged = data.reference_wing !== null;
    const place = (x: number, share: number | null) => `${formatNumber(x)} m${share === null ? "" : `, ${(100 * share).toFixed(0)} %`}`;
    const chord = winged ? " The percentage is the place on the mean chord of the reference wing." : "";
    rows.push(
      { label: winged ? "Wing area" : "Reference area", value: `${formatNumber(data.ref_area)} m²`, hint: "Area that the coefficients refer to" },
      { label: winged ? "Mean chord" : "Diameter", value: `${formatNumber(data.ref_length)} m`, hint: "Length that the pitching moment and the static margin refer to" },
      { label: "Center of gravity", value: cg === null ? "not set" : place(cg, data.cg_on_chord), hint: cg === null ? "Add the mass properties of the vehicle to get its static margin" : `Distance from the nose.${chord}` },
      { label: "Neutral point", value: place(np, data.neutral_point_on_chord), hint: `Distance from the nose. The vehicle is stable in pitch with its center of gravity ahead of this point.${chord}` },
    );
    if (margin !== null) rows.push({ label: "Static margin", value: winged ? `${(100 * margin).toFixed(1)} %` : `${margin.toFixed(2)} cal`, unstable: margin < 0, hint: margin < 0 ? "Unstable in pitch: the center of gravity is behind the neutral point" : "Neutral point behind the center of gravity. Positive is stable in pitch" });
    if (yaw !== null) rows.push({ label: "Yaw stiffness Cnβ", value: `${yaw.toFixed(3)} /rad`, unstable: yaw < 0, hint: yaw < 0 ? "Unstable in yaw: the vehicle turns away from the wind. A larger fin helps" : "Positive: the vehicle turns back into the wind" });
    if (winged) rows.push({ label: "Dihedral effect Clβ", value: `${roll.toFixed(3)} /rad`, unstable: roll > 0, hint: roll > 0 ? "The vehicle rolls into a sideslip. More dihedral helps" : "Negative: the vehicle rolls out of a sideslip" });
    if (data.alpha_trim !== null) rows.push({ label: "Trim angle", value: `${data.alpha_trim.toFixed(1)}°`, hint: "Angle of attack without a pitching moment, with the controls at zero" });
  }
  return (
    <section className={isFetching && isPlaceholderData ? "stability old" : "stability"} aria-label="Stability from AVL" aria-busy={isFetching}>
      <h3>Stability<span className="light">{isFetching ? "AVL is running" : data && !problem ? `AVL, Mach ${formatNumber(data.mach)}` : ""}</span></h3>
      {problem && <p className="hint"><LinkedText text={problem} /></p>}
      <dl>
        {rows.map((row) => (
          <div key={row.label} title={row.hint} className={row.unstable ? "unstable" : undefined}>
            <dt>{row.label}</dt>
            <dd>{row.value}</dd>
          </div>
        ))}
      </dl>
      {ready && <button type="button" onClick={onRun} title="Run AVL with a flight log, plots and control derivatives">Run and save in Flight Deck</button>}
      {ready && <a className="link" href={avlFilesUrl(vehicle.id)} download title="Download the .avl file with its airfoils and bodies, to use in AVL outside YAADO">Export AVL files</a>}
    </section>
  );
}
