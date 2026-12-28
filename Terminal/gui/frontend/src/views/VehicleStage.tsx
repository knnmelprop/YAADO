import { lazy, Suspense, useMemo } from "react";
import type { VehicleDetail } from "../api/client";
import { shapeParts } from "../scene/parts";
import type { ViewerProps } from "../scene/Viewer";

const Viewer = lazy(() => import("../scene/Viewer"));

type Interaction = Pick<ViewerProps, "selected" | "onPick" | "travel" | "onMove" | "handle">;

/** The vehicle in 3D, or what it still needs to be drawn. */
export function VehicleStage({ vehicle, ...interaction }: { vehicle: VehicleDetail } & Interaction) {
  const { shape, config } = vehicle;
  const parts = useMemo(() => shapeParts(shape), [shape]);
  if (parts.length === 0)
    return (
      <div className="stage empty">
        <p>{shape.problem ?? "Nothing to draw yet."}</p>
      </div>
    );
  return (
    <div className="stage">
      <Suspense fallback={null}>
        <Viewer label={`${config.name} in 3D`} parts={parts} cg={shape.cg} {...interaction} />
      </Suspense>
    </div>
  );
}
