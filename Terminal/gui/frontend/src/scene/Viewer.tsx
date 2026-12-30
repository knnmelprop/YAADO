import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { formatNumber } from "../format";
import { ACCENT, usePalette } from "../theme";
import { alongAxis, CG, dragStep, dragTo, type Travel } from "./drag";
import { buildPart } from "./geometry";
import type { Part } from "./parts";

export interface ViewerProps {
  label: string;
  parts: Part[];
  /** Names of the parts to stress; the others are drawn in gray. */
  selected?: string[];
  /** Distance of the center of gravity from the nose. */
  cg?: number | null;
  /** Called with the part under a click, and whether it adds to the selection. */
  onPick?: (name: string, add: boolean) => void;
  /** Parts that can be dragged along the body once they are selected. */
  travel?: Record<string, Travel>;
  /** Save a dragged part. If this fails, the part goes back. */
  onMove?: (name: string, position: number) => Promise<unknown>;
  handle?: Ref<ViewerHandle>;
}

export interface ViewerHandle {
  /** Place on the body axis below a point of the window [m from the nose]. */
  locate: (x: number, y: number) => number | null;
}

interface Stage {
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  draw: () => void;
}

/** A part being dragged, and where it is now. */
interface Drag {
  name: string;
  travel: Travel;
  objects: THREE.Object3D[];
  grip: THREE.Vector3;
  start: number;
  position: number;
}

/** Pointer travel [px] below which a press is a click. */
const CLICK_PX = 5;
/** Reach of the small marker of the center of gravity [px]. */
const MARKER_PX = 14;

const NONE: string[] = [];

/** Direction from the vehicle to the camera at the start: from the front quarter. */
const START = new THREE.Vector3(-0.42, 0.34, 1).normalize();

/** 3D view of a vehicle or a mesh. Drag turns it; the wheel zooms once it has the focus. */
export default function Viewer(props: ViewerProps) {
  const { label, parts, selected = NONE, cg, handle } = props;
  const latest = useRef(props);
  latest.current = props;
  const box = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  const fitted = useRef("");
  const [failed, setFailed] = useState(false);
  const [pointed, setPointed] = useState<string | null>(null);
  const [dragged, setDragged] = useState<number | null>(null);
  const palette = usePalette();

  useEffect(() => {
    const element = box.current!;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setFailed(true);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    element.append(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(24, 1, 0.01, 1000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableZoom = false;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x777788, 1.6), camera);
    const lamp = new THREE.DirectionalLight(0xffffff, 1.9);
    lamp.position.set(-2, 3, 2);
    camera.add(lamp);

    // Draw only when something changed: an idle page must not keep the GPU busy.
    let pending = 0;
    const draw = () => {
      pending ||= requestAnimationFrame(() => {
        pending = 0;
        renderer.render(scene, camera);
      });
    };
    controls.addEventListener("change", draw);
    const resize = new ResizeObserver(() => {
      const { clientWidth: width, clientHeight: height } = element;
      if (!width || !height) return;
      renderer.setSize(width, height);
      camera.aspect = width / height;
      if (stage.current) fit(stage.current, false);
      draw();
    });
    resize.observe(element);
    const focus = () => (controls.enableZoom = true);
    const blur = () => (controls.enableZoom = false);
    element.addEventListener("focus", focus);
    element.addEventListener("blur", blur);
    stage.current = { scene, camera, controls, draw };
    const stopInteracting = interact(element, stage.current, latest, setPointed, setDragged);

    return () => {
      stopInteracting();
      stage.current = null;
      fitted.current = "";
      cancelAnimationFrame(pending);
      resize.disconnect();
      element.removeEventListener("focus", focus);
      element.removeEventListener("blur", blur);
      controls.dispose();
      scene.traverse(release);
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  useEffect(() => {
    const current = stage.current;
    if (!current) return;
    const model = new THREE.Group();
    model.name = "model";
    const colors = { hull: palette.hull, edge: ACCENT, muted: palette.track };
    const stressed = parts.filter((part) => selected.includes(part.name)).length;
    for (const part of parts) {
      const dimmed = stressed > 0 && !selected.includes(part.name);
      const group = new THREE.Group().add(...buildPart(part, colors, dimmed));
      group.name = part.name;
      model.add(group);
    }
    const old = current.scene.getObjectByName("model");
    old?.traverse(release);
    old?.removeFromParent();
    current.scene.add(model);

    const size = new THREE.Box3().setFromObject(model).getSize(new THREE.Vector3());
    if (cg !== null && cg !== undefined && parts.length > 0)
      model.add(cgMarker(cg, size, palette.focus, selected.includes(CG)));
    // Keep the user's view while editing, unless the size changed a lot.
    const key = parts.length > 0 ? size.toArray().map((edge) => Math.round(Math.log2(edge + 1e-3) * 4)).join() : "";
    if (key !== fitted.current) fit(current, true);
    fitted.current = key;
    current.draw();
  }, [parts, selected.join(), cg, palette]);

  useImperativeHandle(handle, () => ({
    locate: (x, y) => {
      if (!stage.current || !box.current) return null;
      const { origin, direction } = rayAt(box.current, stage.current.camera, x, y).ray;
      return alongAxis([0, 0, 0], origin.toArray(), direction.toArray());
    },
  }));

  if (failed) return <p className="viewer empty">This browser cannot draw in 3D (WebGL is off).</p>;
  return (
    <div className="viewer">
      <div ref={box} className="canvas" role="img" aria-label={label} tabIndex={0} />
      {(dragged !== null || pointed) && (
        <p className="viewer-name" aria-live="polite">
          {dragged === null ? pointed!.replaceAll("_", " ") : `${dragged} m from the nose`}
        </p>
      )}
      <div className="viewer-foot">
        {cg !== null && cg !== undefined && (
          <p>
            <span aria-hidden="true" /> Center of gravity, {formatNumber(cg)} m from the nose
          </p>
        )}
        <button type="button" className="link" onClick={() => stage.current && reset(stage.current)}>
          Reset view
        </button>
      </div>
    </div>
  );
}

function reset(stage: Stage): void {
  fit(stage, true);
  stage.draw();
}

/** Place the camera so that the model fills the view, from the start direction if `turn`. */
function fit({ scene, camera, controls }: Stage, turn: boolean): void {
  const model = scene.getObjectByName("model");
  if (!model || model.children.length === 0) return;
  const box = new THREE.Box3().setFromObject(model);
  const center = box.getCenter(new THREE.Vector3());
  const direction = turn ? START.clone() : camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(center);
  camera.position.copy(center).add(direction);
  camera.lookAt(center);
  camera.updateMatrixWorld();

  // The distance at which every corner of the box is inside the view.
  const slopeY = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const slopeX = slopeY * camera.aspect;
  const toView = camera.matrixWorld.clone().setPosition(0, 0, 0).invert();
  let distance = 0;
  for (let i = 0; i < 8; i += 1) {
    const corner = new THREE.Vector3(
      i & 1 ? box.max.x : box.min.x,
      i & 2 ? box.max.y : box.min.y,
      i & 4 ? box.max.z : box.min.z,
    )
      .sub(center)
      .applyMatrix4(toView);
    distance = Math.max(distance, corner.z + Math.max(Math.abs(corner.x) / slopeX, Math.abs(corner.y) / slopeY));
  }
  distance *= 1.04;
  camera.position.copy(center).addScaledVector(direction, distance);
  camera.near = distance / 100;
  camera.far = distance * 20;
  camera.updateProjectionMatrix();
  controls.minDistance = distance / 12;
  controls.maxDistance = distance * 4;
  controls.update();
}

function rayAt(element: HTMLElement, camera: THREE.Camera, x: number, y: number): THREE.Raycaster {
  const { left, top, width, height } = element.getBoundingClientRect();
  const caster = new THREE.Raycaster();
  caster.setFromCamera(new THREE.Vector2(((x - left) / width) * 2 - 1, 1 - ((y - top) / height) * 2), camera);
  return caster;
}

/** The part under the pointer. The marker shows through the body, so it comes first. */
function partAt(element: HTMLElement, { scene, camera }: Stage, x: number, y: number) {
  const model = scene.getObjectByName("model");
  if (!model) return null;
  const marker = model.getObjectByName(CG);
  if (marker) {
    const { left, top, width, height } = element.getBoundingClientRect();
    const spot = marker.position.clone().project(camera);
    const away = Math.hypot(left + ((spot.x + 1) / 2) * width - x, top + ((1 - spot.y) / 2) * height - y);
    if (away < MARKER_PX) return { name: CG, point: marker.position.clone() };
  }
  const hit = rayAt(element, camera, x, y)
    .intersectObjects(model.children, true)
    .find(({ object }) => object instanceof THREE.Mesh);
  if (!hit) return null;
  let part = hit.object;
  while (part.parent && part.parent !== model) part = part.parent;
  return { name: part.name, point: hit.point };
}

/** Pick parts with a click and drag the selected ones along the body. */
function interact(
  element: HTMLElement,
  stage: Stage,
  latest: { current: ViewerProps },
  point: (name: string | null) => void,
  report: (position: number | null) => void,
): () => void {
  let press: { x: number; y: number } | null = null;
  let drag: Drag | null = null;

  const down = (event: PointerEvent) => {
    if (event.button !== 0 || !latest.current.onPick) return;
    press = { x: event.clientX, y: event.clientY };
    const hit = partAt(element, stage, event.clientX, event.clientY);
    const travel = hit && latest.current.travel?.[hit.name];
    if (!hit || !travel || !latest.current.selected?.includes(hit.name) || event.ctrlKey || event.metaKey || event.shiftKey) return;
    // Hold the view still: this press moves the part.
    stage.controls.enabled = false;
    element.setPointerCapture(event.pointerId);
    const { origin, direction } = rayAt(element, stage.camera, event.clientX, event.clientY).ray;
    const start = alongAxis(hit.point.toArray(), origin.toArray(), direction.toArray());
    const object = stage.scene.getObjectByName("model")!.children.filter((child) => child.name === hit.name);
    if (start !== null) drag = { name: hit.name, travel, objects: object, grip: hit.point, start, position: travel.position };
  };

  const move = (event: PointerEvent) => {
    if (drag) {
      if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) < CLICK_PX) return;
      press = null;
      const { origin, direction } = rayAt(element, stage.camera, event.clientX, event.clientY).ray;
      const now = alongAxis(drag.grip.toArray(), origin.toArray(), direction.toArray());
      if (now === null) return;
      const body = latest.current.parts.reduce((far, part) => Math.max(far, extent(part.vertices)), 0);
      drag.position = dragTo(drag.travel, now - drag.start, dragStep(body));
      shift(drag, drag.position);
      report(drag.position);
      stage.draw();
      return;
    }
    if (event.buttons || !latest.current.onPick) return;
    const name = partAt(element, stage, event.clientX, event.clientY)?.name ?? null;
    const ready = name && latest.current.travel?.[name] && latest.current.selected?.includes(name);
    element.style.cursor = ready ? "ew-resize" : name ? "pointer" : "";
    point(name);
  };

  const up = (event: PointerEvent) => {
    const done = drag;
    drag = null;
    stage.controls.enabled = true;
    report(null);
    const click = press && Math.hypot(event.clientX - press.x, event.clientY - press.y) < CLICK_PX;
    press = null;
    if (click && event.type === "pointerup") {
      const hit = partAt(element, stage, event.clientX, event.clientY);
      if (hit) latest.current.onPick?.(hit.name, event.ctrlKey || event.metaKey || event.shiftKey);
      return;
    }
    if (!done || done.position === done.travel.position) return;
    const back = () => {
      shift(done, done.travel.position);
      stage.draw();
    };
    if (event.type === "pointercancel") back();
    else latest.current.onMove?.(done.name, done.position).catch(back);
  };
  const leave = () => point(null);

  // The orbit controls listen on the canvas inside, so these come first.
  element.addEventListener("pointerdown", down, true);
  element.addEventListener("pointermove", move, true);
  element.addEventListener("pointerup", up, true);
  element.addEventListener("pointercancel", up, true);
  element.addEventListener("pointerleave", leave);
  return () => {
    element.removeEventListener("pointerdown", down, true);
    element.removeEventListener("pointermove", move, true);
    element.removeEventListener("pointerup", up, true);
    element.removeEventListener("pointercancel", up, true);
    element.removeEventListener("pointerleave", leave);
  };
}

/** Show a dragged part at a position. The marker sits at its place; other parts start at 0. */
function shift({ objects, name, travel }: Drag, position: number): void {
  for (const object of objects) object.position.x = name === CG ? position : position - travel.position;
}

function extent(vertices: number[]): number {
  let far = 0;
  for (let i = 0; i < vertices.length; i += 3) far = Math.max(far, vertices[i]!);
  return far;
}

/** Marker on the axis that shows through the body. */
function cgMarker(cg: number, size: THREE.Vector3, color: string, large: boolean): THREE.Object3D {
  // The span of an airplane says little about its body.
  const radius = Math.min(Math.max(size.y, size.z), 0.4 * size.x) * (large ? 0.08 : 0.045);
  const material = new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true });
  const marker = new THREE.Mesh(new THREE.OctahedronGeometry(radius), material);
  marker.name = CG;
  marker.position.set(cg, 0, 0);
  marker.renderOrder = 1;
  return marker;
}

function release(object: THREE.Object3D): void {
  if (object instanceof THREE.Mesh || object instanceof THREE.LineSegments) {
    object.geometry.dispose();
    (object.material as THREE.Material).dispose();
  }
}
