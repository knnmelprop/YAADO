import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRun } from "./api/live";
import { useVehicle, useVehicles } from "./api/queries";
import { Logo, ModeButton } from "./components/ui";
import { useKeys } from "./keys";
import { SessionContext, TABS, useRoute, useSession, type Session, type Tab } from "./session";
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
  const [notice, setNotice] = useState<string | null>(null);
  const deck = useDeck();
  const { run, connected } = useRun();
  const { data: vehicles } = useVehicles();

  const notify = useCallback((message: string) => setNotice(message), []);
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

  const session = useMemo<Session>(() => ({ route, navigate, notify }), [route.tab, route.vehicle, route.log, navigate, notify]);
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
        <ModeButton />
      </header>
      {!connected && <p className="problem offline" role="alert">YAADO stopped answering. Check the terminal it runs in.</p>}
      <Banner />
      {route.tab === "main" && <MainView />}
      {route.tab === "hangar" && <HangarView />}
      {route.tab === "flight-deck" && <FlightDeck deck={deck} run={run} />}
      {notice && (
        <div className="notice" role="alert">
          {notice}
          <button type="button" className="link" onClick={() => setNotice(null)}>Close</button>
        </div>
      )}
    </SessionContext>
  );
}

/** The vehicle at hand, in large type, with a list to change it. */
function Banner() {
  const { route, navigate } = useSession();
  const { data: vehicles } = useVehicles();
  const { data: vehicle } = useVehicle(route.vehicle);
  const usable = (vehicles ?? []).filter((item) => !item.error);
  const groups = [
    { label: "Your vehicles", items: usable.filter((item) => !item.read_only) },
    { label: "Reference examples", items: usable.filter((item) => item.read_only) },
  ];
  return (
    <div className="banner">
      <h1>{vehicle?.config.name.replaceAll("_", " ") ?? "\u00a0"}</h1>
      <div>
        <p>{vehicle ? vehicleFacts(vehicle) : "\u00a0"}</p>
        <label className="switch">
          <span>Change vehicle</span>
          <select value={route.vehicle ?? ""} onChange={(event) => navigate({ vehicle: event.target.value, log: null })}>
            {groups
              .filter((group) => group.items.length > 0)
              .map((group) => (
                <optgroup key={group.label} label={group.label}>
                  {group.items.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name.replaceAll("_", " ")}
                    </option>
                  ))}
                </optgroup>
              ))}
          </select>
        </label>
      </div>
    </div>
  );
}
