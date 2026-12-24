import { useState } from "react";
import { useComponents, useSolvers, useVehicle, useVehicleActions, useVehicles } from "../api/queries";
import { FlightLogs } from "../components/FlightLogs";
import { Icon } from "../components/icons";
import { Results } from "../components/Results";
import { Head, NameDialog } from "../components/ui";
import { useSession } from "../session";
import type { Deck } from "./deck";
import { SolverList } from "./SolverList";
import { VehicleList } from "./VehicleList";
import { VehicleStage } from "./VehicleStage";
import { componentFacts, installedComponents } from "./vehicles";
import { freeName } from "../forms";

/** Overview: all vehicles and runs on the left, a preview of the chosen one on the right. */
export function MainView({ deck }: { deck: Deck }) {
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
      <main>{route.log ? <Results logId={route.log} /> : <VehiclePreview deck={deck} />}</main>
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

/** The vehicle, its components, and everything that YAADO can calculate for it. */
function VehiclePreview({ deck }: { deck: Deck }) {
  const { route, navigate, select } = useSession();
  const { data: vehicle, error } = useVehicle(route.vehicle);
  const { data: catalog } = useComponents();
  const { data: solvers } = useSolvers();
  if (error) return <p className="problem">{error.message}</p>;
  if (!vehicle) return null;
  const installed = installedComponents(vehicle.config);
  const ready = vehicle.solvers.filter((solver) => solver.ready).length;
  const open = (name: string) => {
    select([name]);
    navigate({ tab: "hangar" });
  };
  return (
    <>
      <Head title="Vehicle">
        <button type="button" onClick={() => navigate({ tab: "hangar" })}>Open in Hangar</button>
        <button type="button" className="primary" onClick={() => navigate({ tab: "flight-deck" })}>Open in Flight Deck</button>
      </Head>
      <div className="inspector">
        <VehicleStage vehicle={vehicle} onPick={(name) => installed.some((item) => item.name === name) && open(name)} />
        <ul className="rows parts">
          {installed.map(({ name, component }) => {
            const info = catalog?.find((item) => item.type === component.type);
            return (
              <li key={name}>
                <button type="button" className="row" title="Open in Hangar" onClick={() => open(name)}>
                  <span className="named">
                    <Icon names={[component.type]} />
                    {name.replaceAll("_", " ")}
                  </span>
                  <small>{componentFacts(info, component)}</small>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
      <Head title={<>Analyses <span className="light">{ready} of {vehicle.solvers.length} can run on this vehicle</span></>} />
      {solvers && (
        <div className="analyses">
          <SolverList solvers={solvers} vehicle={vehicle} onSelect={(id) => {
            deck.select(id);
            navigate({ tab: "flight-deck", log: null });
          }} />
        </div>
      )}
    </>
  );
}
