import { lazy, Suspense, useMemo } from "react";
import type { VehicleDetail } from "../api/client";
import { shapeParts } from "../scene/parts";

const Viewer = lazy(() => import("../scene/Viewer"));

/** The vehicle in 3D, or what it still needs to be drawn. */
export function VehicleStage({ vehicle, highlight }: { vehicle: VehicleDetail; highlight?: string | null }) {
  const { shape, config } = vehicle;
  const parts = useMemo(() => shapeParts(shape), [shape]);
  if (parts.length === 0)
    return (
      <div className="stage empty">
        <p>{shape.problem ?? "Nothing to draw yet."}</p>
      </div>
    );
  const known = parts.some((part) => part.name === highlight);
  return (
    <div className="stage">
      <Suspense fallback={null}>
        <Viewer label={`${config.name} in 3D`} parts={parts} highlight={known ? highlight : null} cg={shape.cg} />
      </Suspense>
    </div>
  );
}
