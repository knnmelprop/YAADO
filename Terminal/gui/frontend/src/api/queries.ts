import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, unwrap, type VehicleConfig, type VehicleDetail, type VehicleTemplate } from "./client";

/** The solver behind the numbers beside the drawing of a vehicle. */
export const AVL = "avl_vortex_lattice";

export const useSolvers = () =>
  useQuery({
    queryKey: ["solvers"],
    queryFn: () => unwrap(api.GET("/api/solvers")),
    staleTime: Infinity,
  });

export const useComponents = () =>
  useQuery({
    queryKey: ["components"],
    queryFn: () => unwrap(api.GET("/api/components")),
    staleTime: Infinity,
  });

export const useVehicles = () =>
  useQuery({ queryKey: ["vehicles"], queryFn: () => unwrap(api.GET("/api/vehicles")) });

export const useVehicle = (id: string | null) =>
  useQuery({
    queryKey: ["vehicle", id],
    queryFn: () => unwrap(api.GET("/api/vehicle", { params: { query: { id: id! } } })),
    enabled: id !== null,
  });

/** What AVL says about a vehicle. It runs again for every saved change; until then the last answer stays. */
export const useStability = (vehicle: VehicleDetail, wanted = true) => {
  const ready = vehicle.solvers.some((item) => item.solver_id === AVL && item.ready);
  return useQuery({
    // An answer belongs to the values it was computed for, so an undo finds the old one again.
    queryKey: ["stability", vehicle.id, vehicle.config],
    queryFn: ({ signal }) => unwrap(api.GET("/api/vehicle/stability", { params: { query: { id: vehicle.id } }, signal })),
    enabled: ready && wanted,
    staleTime: Infinity,
    // Another window that shows the same vehicle may have stopped the run.
    retry: (count, error) => error instanceof ApiError && error.status === 409 && count < 5,
    placeholderData: (last, query) => (query?.queryKey[1] === vehicle.id ? last : undefined),
  });
};

export const useFlightLogs = () =>
  useQuery({ queryKey: ["flightlogs"], queryFn: () => unwrap(api.GET("/api/flightlogs")) });

export const useFlightLog = (id: string | null) =>
  useQuery({
    queryKey: ["flightlog", id],
    queryFn: () => unwrap(api.GET("/api/flightlog", { params: { query: { id: id! } } })),
    enabled: id !== null,
    staleTime: Infinity,
  });

export const useSurface = (id: string, path: string, solution: string | null) =>
  useQuery({
    queryKey: ["surface", id, path, solution],
    queryFn: () =>
      unwrap(
        api.GET("/api/flightlog/surface", {
          params: { query: { id, path, solution: solution ?? undefined } },
        }),
      ),
    staleTime: Infinity,
  });

/** Changes to vehicle files. Each one refreshes the list and the vehicle it returns. */
export function useVehicleActions() {
  const client = useQueryClient();
  const store = (vehicle: VehicleDetail) => {
    client.setQueryData(["vehicle", vehicle.id], vehicle);
    return client.invalidateQueries({ queryKey: ["vehicles"] });
  };
  const save = useMutation({
    mutationFn: ({ id, config }: { id: string; config: VehicleConfig }) =>
      unwrap(api.PUT("/api/vehicle", { params: { query: { id } }, body: config })),
    // Saves of one vehicle must not overtake each other.
    scope: { id: "save-vehicle" },
    onSuccess: (vehicle) => client.setQueryData(["vehicle", vehicle.id], vehicle),
  });
  const create = useMutation({
    mutationFn: ({ template = "empty", ...body }: { name: string; copy_of?: string; template?: VehicleTemplate }) =>
      unwrap(api.POST("/api/vehicles", { body: { ...body, template } })),
    onSuccess: store,
  });
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      unwrap(api.PATCH("/api/vehicle", { params: { query: { id } }, body: { name } })),
    onSuccess: store,
  });
  const remove = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/vehicle", { params: { query: { id } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["vehicles"] }),
  });
  return { save, create, rename, remove };
}
