import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRun } from "./api/live";
import { useVehicle, useVehicles } from "./api/queries";
import { CrashGuard } from "./components/CrashGuard";
import { Select } from "./components/Select";
import { Logo, ModeButton } from "./components/ui";
import { useKeys } from "./keys";
import { SessionContext, TABS, useRoute, useSession, type NoticeAction, type Session, type Tab } from "./session";
import { toggleMode } from "./theme";
import { useDeck } from "./views/deck";
import { FlightDeck } from "./views/FlightDeck";
import { HangarView } from "./views/HangarView";
import { MainView } from "./views/MainView";
import { vehicleFacts } from "./views/vehicles";

const NOTICE_MS = 8000;
const KEYS: Record<Tab, string> = { main: "m", hangar: "h", "flight-deck": "f" };

export function App() {
  const [route, navigate] = useRoute();
  const [notice, setNotice] = useState<{ message: string; action?: NoticeAction } | null>(null);
  const [selected, setSelected] = useState<{ vehicle: string | null; names: string[] }>({ vehicle: null, names: [] });
  const deck = useDeck();
  const { run, connected } = useRun();
  const { data: vehicles } = useVehicles();

  const notify = useCallback((message: string, action?: NoticeAction) => {
    const next = { message, action };
    setNotice(next);
    return () => setNotice((shown) => (shown === next ? null : shown));
  }, []);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(null), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice]);

  // Open a vehicle at the start, or when the one in the address is gone.
  useEffect(() => {
    if (!vehicles || vehicles.some((item) => item.id === route.vehicle)) return;
    const first = vehicles.find((item) => !item.error);
    if (first) navigate({ vehicle: first.id });
  }, [vehicles, route.vehicle, navigate]);

  // Show the results of a run that ended while this page was open.
  const watched = useRef<number | null>(null);
  useEffect(() => {
    if (!run) return;
    if (run.state === "running") watched.current = run.id;
    else if (watched.current === run.id) {
      watched.current = null;
      const last = run.stages.findLast((stage) => stage.log_id)?.log_id;
      if (last) navigate({ log: last });
    }
  }, [run, navigate]);

  useKeys({
    m: () => navigate({ tab: "main" }),
    h: () => navigate({ tab: "hangar" }),
    f: () => navigate({ tab: "flight-deck" }),
    d: toggleMode,
  });

  const session = useMemo<Session>(
    () => ({
      route,
      navigate,
      notify,
      // Another vehicle may have components of the same name.
      selection: selected.vehicle === route.vehicle ? selected.names : [],
      select: (names) => setSelected({ vehicle: route.vehicle, names }),
    }),
    [route.tab, route.vehicle, route.log, navigate, notify, selected],
  );
  return (
    <SessionContext value={session}>
      <header>
        <Logo />
        <nav aria-label="Views">
          {Object.entries(TABS).map(([tab, name]) => (
            <button key={tab} type="button" aria-current={tab === route.tab ? "page" : undefined}
              title={`${name} (${KEYS[tab as Tab]})`} onClick={() => navigate({ tab: tab as Tab })}>
              {name}
              {tab === "flight-deck" && run?.state === "running" && route.tab !== tab && <span className="light"> running</span>}
            </button>
          ))}
        </nav>
        <VehiclePicker />
        <ModeButton />
      </header>
      {!connected && <p className="problem offline" role="alert">YAADO stopped answering. Check the terminal it runs in.</p>}
      <CrashGuard resetOn={route}>
        {route.tab === "main" && <MainView deck={deck} />}
        {route.tab === "hangar" && <HangarView deck={deck} />}
        {route.tab === "flight-deck" && <FlightDeck deck={deck} run={run} />}
      </CrashGuard>
      {notice && (
        <div className="notice" role="alert">
          {notice.message}
          {notice.action && (
            <button type="button" className="link" onClick={() => {
              notice.action!.run();
              setNotice(null);
            }}>{notice.action.label}</button>
          )}
          <button type="button" className="link" onClick={() => setNotice(null)}>Close</button>
        </div>
      )}
    </SessionContext>
  );
}

/** The vehicle at hand. Its name opens the list to change it. */
function VehiclePicker() {
  const { route, navigate } = useSession();
  const { data: vehicles } = useVehicles();
  const { data: vehicle } = useVehicle(route.vehicle);
  const choices = (vehicles ?? [])
    .filter((item) => !item.error)
    .map((item) => ({ value: item.id, label: item.name.replaceAll("_", " "), group: item.read_only ? "Reference examples" : "Your vehicles" }))
    .sort((one, other) => Number(one.group === "Reference examples") - Number(other.group === "Reference examples"));
  return (
    <div className="vehicle">
      <h1>
        <Select className="picker" aria-label="Vehicle" title="Change vehicle" value={route.vehicle ?? ""} choices={choices}
          onChange={(id) => navigate({ vehicle: id, log: null })} />
      </h1>
      <p>{vehicle ? vehicleFacts(vehicle) : "\u00a0"}</p>
    </div>
  );
}
