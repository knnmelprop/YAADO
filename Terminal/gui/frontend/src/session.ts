import { createContext, useCallback, useContext, useSyncExternalStore } from "react";

export const TABS = { main: "Main", hangar: "Hangar", "flight-deck": "Flight Deck" } as const;
export type Tab = keyof typeof TABS;

/** What the page shows. It lives in the address, so reload and the back button work. */
export interface Route {
  tab: Tab;
  vehicle: string | null;
  log: string | null;
}

export function parseRoute(hash: string): Route {
  const [path = "", query = ""] = hash.replace(/^#\/?/, "").split("?");
  const params = new URLSearchParams(query);
  return {
    tab: path in TABS ? (path as Tab) : "main",
    vehicle: params.get("vehicle"),
    log: params.get("log"),
  };
}

export function formatRoute(route: Route): string {
  const params = new URLSearchParams();
  if (route.vehicle) params.set("vehicle", route.vehicle);
  if (route.log) params.set("log", route.log);
  const query = params.toString();
  return `#/${route.tab}${query ? `?${query}` : ""}`;
}

/** Results of one vehicle do not stay open next to another one. */
export function nextRoute(route: Route, change: Partial<Route>): Route {
  const leaves = change.vehicle !== undefined && change.vehicle !== route.vehicle && route.vehicle !== null;
  return { ...route, ...(leaves ? { log: null } : {}), ...change };
}

function subscribe(listener: () => void): () => void {
  window.addEventListener("hashchange", listener);
  return () => window.removeEventListener("hashchange", listener);
}

export function useRoute(): [Route, (change: Partial<Route>) => void] {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const navigate = useCallback((change: Partial<Route>) => {
    window.location.hash = formatRoute(nextRoute(parseRoute(window.location.hash), change));
  }, []);
  return [parseRoute(hash), navigate];
}

export interface Session {
  route: Route;
  navigate: (change: Partial<Route>) => void;
  /** Names of the selected components of the vehicle at hand. */
  selection: string[];
  select: (names: string[]) => void;
  /** Show a short message, for example after a failed action. Returns a function that takes it away early. */
  notify: (message: string, action?: NoticeAction) => () => void;
}

/** Something to do about a message, such as taking a change back. */
export interface NoticeAction {
  label: string;
  run: () => void;
}

export const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("SessionContext is missing");
  return session;
}
