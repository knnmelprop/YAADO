import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type ComponentInfo = Schemas["ComponentInfo"];
export type FieldOption = Schemas["FieldOption"];
export type FlightLogDetail = Schemas["FlightLogDetail"];
export type FlightLogGroup = Schemas["FlightLogGroup"];
export type FlightLogSummary = Schemas["FlightLogSummary"];
export type FormField = Schemas["FormField"];
export type LogFile = Schemas["LogFile"];
export type Metric = Schemas["Metric"];
export type PartPreset = Schemas["PartPreset"];
export type RecordTable = Schemas["RecordTable"];
export type RunStatus = Schemas["RunStatus"];
export type Series = Schemas["Series"];
export type SeriesColumn = Schemas["SeriesColumn"];
export type SeriesMarker = Schemas["SeriesMarker"];
export type SolverInfo = Schemas["SolverInfo"];
export type SolverReadiness = Schemas["SolverReadiness"];
export type Stability = Schemas["Stability"];
export type StageStatus = Schemas["StageStatus"];
export type SurfaceMesh = Schemas["SurfaceMesh"];
export type VehicleConfig = Schemas["BaseVehicleConfig"];
export type VehicleDetail = Schemas["VehicleDetail"];
export type VehicleShape = Schemas["VehicleShape"];
export type VehicleSummary = Schemas["VehicleSummary"];
export type VehicleTemplate = Schemas["NewVehicle"]["template"];
export type Wing = Schemas["Wings"];

export const api = createClient<paths>({
  baseUrl: window.location.origin,
  fetch: (request) => window.fetch(request),
});

/** One rejected value: where it sits in the request body, and what is wrong with it. */
export interface FieldProblem {
  path: (string | number)[];
  message: string;
}

/** A request the server refused. `fields` is filled when it names the values at fault. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly fields: FieldProblem[] = [],
  ) {
    super(message);
  }
}

/** Return the data of a response, or throw what the server said about it. */
export async function unwrap<T>(
  request: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await request;
  } catch {
    throw new ApiError("YAADO does not answer. Is it still running in the terminal?", 0);
  }
  if (result.response.ok) return result.data as T;
  const detail = (result.error as { detail?: unknown } | undefined)?.detail;
  if (Array.isArray(detail)) {
    const fields = detail.map((item: { loc: (string | number)[]; msg: string }) => ({
      path: item.loc.filter((part) => part !== "body"),
      message: item.msg.replace(/^Value error, /, ""),
    }));
    const first = fields[0];
    throw new ApiError(first ? `${first.path.join(" ")}: ${first.message}` : "Invalid request", 422, fields);
  }
  const text = typeof detail === "string" ? detail : `The server answered ${result.response.status}.`;
  throw new ApiError(text, result.response.status);
}

/** Address of the AVL input files of a vehicle, as a ZIP archive. */
export function avlFilesUrl(vehicleId: string): string {
  return `/api/vehicle/avl?${new URLSearchParams({ id: vehicleId })}`;
}

/** Address of a file of a saved run. */
export function fileUrl(logId: string, path: string): string {
  return `/api/flightlog/file?${new URLSearchParams({ id: logId, path })}`;
}
