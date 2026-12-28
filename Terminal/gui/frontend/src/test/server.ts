import { vi } from "vitest";
import type { RunStatus, SolverInfo, VehicleDetail, VehicleSummary } from "../api/client";

export const ROCKET: VehicleDetail = {
  id: "Rocket/Rocket.toml",
  path: "/home/club/YAADO/Hangar/Rocket/Rocket.toml",
  read_only: false,
  config: {
    name: "Rocket",
    bodies: { fuselage: { type: "axisymmetric_body", length: 2, diameter: 0.1, nose_type: "ogive" } },
  } as unknown as VehicleDetail["config"],
  shape: { parts: [], length: 2, radius: 0.05, problem: "Add fins", assumptions: [], cg: null },
  solvers: [
    { solver_id: "boost", ready: true, message: "", options: {} },
    { solver_id: "flow", ready: false, message: "SU2 is not installed. See https://su2code.github.io.", options: {} },
  ],
};

const number = { kind: "number", unit: "deg", description: "", required: true, exclusive_minimum: false, preselect: false, placeholder: "" };

export const SOLVERS = [
  {
    id: "boost",
    name: "Boost",
    discipline: "FLIGHT DYNAMICS",
    fidelity: 0,
    description: "Flies the boost phase.",
    parameters: [{ ...number, name: "angle", label: "Launch angle", default: 83, maximum: 90 }],
    headline: [],
  },
  { id: "flow", name: "Flow", discipline: "AERODYNAMICS", fidelity: 2, description: "", parameters: [], headline: [] },
] as unknown as SolverInfo[];

export interface Request_ {
  method: string;
  path: string;
  body: unknown;
}

/** Answer the page's requests from memory. Returns the requests that change something. */
export function serve(answers: Record<string, (body: unknown) => Response | unknown> = {}): Request_[] {
  const sent: Request_[] = [];
  const summary: VehicleSummary = { id: ROCKET.id, name: "Rocket", read_only: false, error: null } as VehicleSummary;
  const all: Record<string, (body: unknown) => unknown> = {
    "GET /api/solvers": () => SOLVERS,
    "GET /api/vehicles": () => [summary],
    "GET /api/vehicle": () => ROCKET,
    "GET /api/flightlogs": () => [],
    "GET /api/components": () => [],
    ...answers,
  };
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname;
    const key = `${request.method} ${path}`;
    const text = await request.text();
    const body: unknown = text ? JSON.parse(text) : null;
    if (request.method !== "GET") sent.push({ method: request.method, path, body });
    const answer = all[key]?.(body);
    if (answer instanceof Response) return answer;
    return Response.json(answer ?? { detail: `No answer for ${key}` }, { status: answer === undefined ? 404 : 200 });
  });
  return sent;
}

/** Replaces the WebSocket; `push` plays the part of the server. */
export class FakeSocket {
  static last: FakeSocket;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.last = this;
  }
  push(run: Partial<RunStatus>): void {
    this.onmessage?.({ data: JSON.stringify({ id: 1, vehicle: "Rocket", state: "running", cancelling: false, stages: [], log: [], ...run }) });
  }
  close(): void {}
}
