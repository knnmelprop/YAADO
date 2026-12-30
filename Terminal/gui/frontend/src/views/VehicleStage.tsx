import { lazy, Suspense, useMemo, type ReactNode } from "react";
import type { VehicleDetail } from "../api/client";
import type { DrawingProps } from "../scene/Drawing";
import { shapeParts } from "../scene/parts";
import type { ViewerProps } from "../scene/Viewer";

const Viewer = lazy(() => import("../scene/Viewer"));
const Drawing = lazy(() => import("../scene/Drawing"));

type Interaction = Pick<ViewerProps, "selected" | "onPick" | "travel" | "onMove" | "handle">;

/** The vehicle in 3D, or what it still needs to be drawn. */
export function VehicleStage({ vehicle, ...interaction }: { vehicle: VehicleDetail } & Interaction) {
  const { shape, config } = vehicle;
  const parts = useMemo(() => shapeParts(shape), [shape]);
  if (parts.length === 0) return <Empty vehicle={vehicle} />;
  return (
    <div className="stage">
      <Suspense fallback={null}>
        <Viewer label={`${config.name} in 3D`} parts={parts} cg={shape.cg} {...interaction} />
      </Suspense>
    </div>
  );
}

/** Three views of the vehicle on one sheet, with `children` in its free corner. */
export function VehicleSheet({ children, ...drawing }: DrawingProps & { children: ReactNode }) {
  const { shape } = drawing.vehicle;
  if (shape.parts.length === 0) return <Empty vehicle={drawing.vehicle} />;
  return (
    <div className="stage sheet">
      <Suspense fallback={null}>
        <Drawing {...drawing}>{children}</Drawing>
      </Suspense>
    </div>
  );
}

function Empty({ vehicle }: { vehicle: VehicleDetail }) {
  return (
    <div className="stage empty">
      <p>{vehicle.shape.problem ?? "Nothing to draw yet."}</p>
    </div>
  );
}
