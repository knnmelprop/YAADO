import { useState } from "react";
import { useComponents, useVehicle, useVehicleActions, useVehicles } from "../api/queries";
import { FlightLogs } from "../components/FlightLogs";
import { Results } from "../components/Results";
import { Head, NameDialog } from "../components/ui";
import { useSession } from "../session";
import { VehicleList } from "./VehicleList";
import { VehicleStage } from "./VehicleStage";
import { componentFacts, installedComponents } from "./vehicles";
import { freeName } from "../forms";

/** Overview: all vehicles and runs on the left, a preview of the chosen one on the right. */
export function MainView() {
  const { route, navigate } = useSession();
  const { data: vehicles } = useVehicles();
  const { create } = useVehicleActions();
  const [naming, setNaming] = useState(false);
  return (
    <div className="columns">
      <aside>
        <Head title="Hangar">
          <button type="button" className="link" onClick={() => setNaming(true)}>New vehicle</button>
        </Head>
        <VehicleList onOpen={(id) => navigate({ vehicle: id, log: null })} muted={route.log !== null} />
        <Head title="FlightLogs">
          <button type="button" className="link" onClick={() => navigate({ tab: "flight-deck" })}>Run an analysis</button>
        </Head>
        <FlightLogs first={vehicles?.find((item) => item.id === route.vehicle)?.name} />
      </aside>
      <main>{route.log ? <Results logId={route.log} /> : <VehiclePreview />}</main>
      {naming && (
        <NameDialog
          title="New vehicle"
          action="Create"
          initial={freeName("Vehicle", (vehicles ?? []).map((v) => v.name))}
          submit={async (name) => navigate({ tab: "hangar", vehicle: (await create.mutateAsync({ name })).id })}
          onClose={() => setNaming(false)}
        />
      )}
    </div>
  );
}

function VehiclePreview() {
  const { route, navigate } = useSession();
  const { data: vehicle, error } = useVehicle(route.vehicle);
  const { data: catalog } = useComponents();
  if (error) return <p className="problem">{error.message}</p>;
  if (!vehicle) return null;
  const ready = vehicle.solvers.filter((solver) => solver.ready).length;
  return (
    <>
      <Head title="Vehicle">
        <button type="button" onClick={() => navigate({ tab: "hangar" })}>Open in Hangar</button>
        <button type="button" className="primary" onClick={() => navigate({ tab: "flight-deck" })}>Open in Flight Deck</button>
      </Head>
      <VehicleStage vehicle={vehicle} />
      <section>
        <h3>Components</h3>
        <table className="components">
          <tbody>
            {installedComponents(vehicle.config).map(({ name, component }) => {
              const info = catalog?.find((item) => item.type === component.type);
              return (
                <tr key={name}>
                  <th scope="row">{name.replaceAll("_", " ")}</th>
                  <td>{info?.label}</td>
                  <td className="mono">{componentFacts(info, component)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      <p className="hint">{ready} of {vehicle.solvers.length} solvers can run on this vehicle.</p>
    </>
  );
}
