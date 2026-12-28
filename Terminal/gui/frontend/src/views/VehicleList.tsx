import type { VehicleSummary } from "../api/client";
import { useVehicles } from "../api/queries";
import { useSession } from "../session";

/** Vehicle files: the user's own, then the reference examples. */
export function VehicleList({ onOpen, muted }: { onOpen: (id: string) => void; muted?: boolean }) {
  const { data: vehicles, error } = useVehicles();
  if (error) return <p className="problem">{error.message}</p>;
  if (!vehicles) return null;
  return (
    <>
      <Group title="Your vehicles" vehicles={vehicles.filter((v) => !v.read_only)} {...{ onOpen, muted }} />
      <Group title="Reference examples" vehicles={vehicles.filter((v) => v.read_only)} {...{ onOpen, muted }} />
    </>
  );
}

function Group(props: { title: string; vehicles: VehicleSummary[]; onOpen: (id: string) => void; muted?: boolean }) {
  const { title, vehicles, onOpen, muted } = props;
  const { route } = useSession();
  return (
    <details open>
      <summary>
        {title}
        <span>{vehicles.length}</span>
      </summary>
      {vehicles.length === 0 && <p className="hint">None yet. Start with a new one or copy an example.</p>}
      <ul className="rows">
        {vehicles.map((vehicle) => (
          <li key={vehicle.id}>
            <button
              type="button"
              className="row"
              aria-pressed={!muted && vehicle.id === route.vehicle}
              disabled={Boolean(vehicle.error)}
              onClick={() => onOpen(vehicle.id)}
            >
              <span>
                {vehicle.name.replaceAll("_", " ")}
                {vehicle.error && <small>{vehicle.error}</small>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}
