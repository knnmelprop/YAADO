import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, unwrap, type ApiError, type ComponentInfo, type VehicleDetail, type VehicleTemplate, type Wing } from "../api/client";
import { AVL, useComponents, useSolvers, useStability, useVehicle, useVehicleActions, useVehicles } from "../api/queries";
import { Fields } from "../components/Fields";
import { PathLine } from "../components/Copy";
import { HoverCard } from "../components/HoverCard";
import { Icon } from "../components/icons";
import { ConfirmDialog, Head, NameDialog, type Choice } from "../components/ui";
import { checkForm, componentToForm, formToComponent, freeName, placeErrors, serverErrors, type FormErrors } from "../forms";
import { useKeys } from "../keys";
import { dragStep, dragTo } from "../scene/drag";
import type { ViewerHandle } from "../scene/Viewer";
import { useSession } from "../session";
import { stageForm, stageRequest, type Deck } from "./deck";
import { useHistory } from "./history";
import { Sections } from "./Sections";
import { StabilityBlock } from "./StabilityBlock";
import { VehicleSheet, VehicleStage } from "./VehicleStage";
import { componentFacts, installedComponents, positionField, travels, withComponent, withRenamed, type Installed } from "./vehicles";

/** Workshop: component store on the left, the vehicle in the middle, its values on the right. */
export function HangarView({ deck }: { deck: Deck }) {
  const { route } = useSession();
  const { data: vehicle, error } = useVehicle(route.vehicle);
  const { data: catalog } = useComponents();
  if (error) return <p className="problem">{error.message}</p>;
  if (!vehicle || !catalog) return null;
  return <Workshop key={vehicle.id} vehicle={vehicle} catalog={catalog} deck={deck} />;
}

type Asking = "copy" | "new" | "rename" | "delete" | null;

const TEMPLATES: Choice<VehicleTemplate>[] = [
  { value: "empty", label: "Empty vehicle", text: "Add every part from the component store" },
  { value: "airplane", label: "Airplane", text: "A body, wing, tailplane and fin of common proportions to change to your design" },
];

/** Buttons for the vehicle file. */
function Library({ vehicle }: { vehicle: VehicleDetail }) {
  const { navigate, notify } = useSession();
  const { data: vehicles } = useVehicles();
  const { create, rename, remove } = useVehicleActions();
  const [asking, setAsking] = useState<Asking>(null);
  const names = (vehicles ?? []).map((item) => item.name);
  const { name } = vehicle.config;
  const close = () => setAsking(null);
  const show = (next: VehicleDetail) => navigate({ vehicle: next.id });
  const erase = () =>
    remove.mutateAsync(vehicle.id).then(
      () => navigate({ vehicle: vehicles?.find((item) => item.id !== vehicle.id && !item.error)?.id ?? null }),
      (e: Error) => notify(e.message),
    );
  return (
    <>
      <button type="button" className="link" onClick={() => setAsking("new")}>New</button>
      {!vehicle.read_only && (
        <>
          <button type="button" className="link" onClick={() => setAsking("copy")}>Copy</button>
          <button type="button" className="link" onClick={() => setAsking("rename")}>Rename</button>
          <button type="button" className="link" onClick={() => setAsking("delete")}>Delete</button>
        </>
      )}
      {vehicle.read_only ? (
        <button type="button" className="primary" onClick={() => setAsking("copy")}>Copy to edit</button>
      ) : (
        <button type="button" onClick={() => navigate({ tab: "flight-deck", log: null })}>Open in Flight Deck</button>
      )}
      {asking === "new" && (
        <NameDialog title="New vehicle" action="Create" initial={freeName("Vehicle", names)} choices={TEMPLATES} onClose={close}
          submit={async (text, template) => show(await create.mutateAsync({ name: text, template }))} />
      )}
      {asking === "copy" && (
        <NameDialog title={`Copy ${name}`} action="Copy" initial={freeName(`${name}_copy`, names)} onClose={close}
          submit={async (text) => show(await create.mutateAsync({ name: text, copy_of: vehicle.id }))} />
      )}
      {asking === "rename" && (
        <NameDialog title={`Rename ${name}`} action="Rename" initial={name} onClose={close}
          submit={async (text) => show(await rename.mutateAsync({ id: vehicle.id, name: text }))} />
      )}
      {asking === "delete" && (
        <ConfirmDialog title={`Delete ${name}?`} action="Delete" confirm={erase} onClose={close}
          text={`This deletes Hangar/${vehicle.id} and, if the vehicle has a folder of its own, everything in it. It cannot be undone.`} />
      )}
    </>
  );
}

const readable = (name: string) => name.replaceAll("_", " ");

/** An entry of the component store. A part sized to the vehicle has a name of its own. */
type StoreEntry = ComponentInfo & { base?: string };

const PARTS = "Airplane parts";
const VIEWS = { drawing: "Drawing", "3d": "3D" } as const;
type StageView = keyof typeof VIEWS;
const VIEW_KEY = "yaado-hangar-view";

/** The view picked last, or the one that suits the vehicle: only wings are shaped in the drawing. */
function useStageView(vehicle: VehicleDetail): [StageView, (view: StageView) => void] {
  const [picked, setPicked] = useState(() => window.localStorage.getItem(VIEW_KEY));
  const winged = Object.values(vehicle.config.aero_surfaces ?? {}).some((component) => component.type === "wing");
  const pick = (view: StageView) => {
    window.localStorage.setItem(VIEW_KEY, view);
    setPicked(view);
  };
  return [picked !== null && picked in VIEWS ? (picked as StageView) : winged ? "drawing" : "3d", pick];
}

function Workshop({ vehicle, catalog, deck }: { vehicle: VehicleDetail; catalog: ComponentInfo[]; deck: Deck }) {
  const { navigate, notify, selection, select } = useSession();
  const { data: solvers } = useSolvers();
  const [view, setView] = useStageView(vehicle);
  const { data: stability } = useStability(vehicle, view === "drawing");
  const client = useQueryClient();
  const { save } = useVehicleActions();
  const [renaming, setRenaming] = useState(false);
  // Renewed when a drag changed a value, so that the form shows it.
  const [revision, setRevision] = useState(0);
  const viewer = useRef<ViewerHandle>(null);
  const flush = useRef<() => Promise<unknown>>(async () => undefined);
  const installed = installedComponents(vehicle.config);
  const active = installed.filter((item) => selection.includes(item.name));
  const single = active.length === 1 ? active[0]! : null;
  const locked = vehicle.read_only;
  const infoOf = (item: Installed) => catalog.find((entry) => entry.type === item.component.type);

  /** The vehicle with every edit so far, also those that this render does not show yet. */
  const latest = useCallback(
    () => client.getQueryData<VehicleDetail>(["vehicle", vehicle.id])?.config ?? vehicle.config,
    [client, vehicle],
  );
  const tell = (error: Error) => notify(error.message);
  const refresh = () => setRevision((old) => old + 1);
  const { edit: write, undo, redo, canUndo, canRedo } = useHistory({
    latest,
    write: (config) => save.mutateAsync({ id: vehicle.id, config }),
    settle: () => flush.current(),
    moved: refresh,
    failed: tell,
  });
  const namesNow = () => installedComponents(latest()).map((item) => item.name);

  const pick = (name: string, more: boolean) => {
    // The marker of the center of gravity stands for the mass properties.
    if (!installed.some((item) => item.name === name)) return;
    const names = active.map((item) => item.name);
    if (!more) select([name]);
    else select(names.includes(name) ? names.filter((other) => other !== name) : [...names, name]);
  };
  const add = (info: StoreEntry, place: number | null = null) => {
    const base = info.base ?? (info.type === "axisymmetric_body" ? "fuselage" : info.type);
    const name = info.store === "mass_properties" ? info.store : freeName(base, namesNow());
    const component: Record<string, unknown> = { ...info.example };
    const field = positionField(info);
    if (field && place !== null) {
      const root = typeof component.chord_root === "number" ? component.chord_root : 0;
      const length = vehicle.shape.length ?? 0;
      component[field] = dragTo({ position: place, low: 0, high: Math.max(0, length - root) }, 0, dragStep(length));
    }
    write(withComponent(latest(), info.store, name, component)).then(() => select([name]), tell);
  };
  const remove = (items: Installed[]) => {
    if (locked || items.length === 0) return;
    const before = latest();
    const without = items.reduce((config, item) => withComponent(config, item.store, item.name, null), before);
    let after: VehicleDetail["config"] | undefined;
    const restore = () => {
      let config = latest();
      if (config === after) {
        write(before).then(() => select(items.map((item) => item.name)), tell);
        return;
      }
      // The vehicle has changed since, so only put the components back.
      const names = items.map((item) => {
        const taken = installedComponents(config).map((other) => other.name);
        const name = item.store === "mass_properties" ? item.name : freeName(item.name, taken);
        config = withComponent(config, item.store, name, item.component);
        return name;
      });
      write(config).then(() => select(names), tell);
    };
    write(without).then(() => {
      after = latest();
      select([]);
      const what = items.length === 1 ? readable(items[0]!.name) : `${items.length} components`;
      notify(`Removed ${what}.`, { label: "Undo", run: restore });
    }, tell);
  };
  /** Save values that were changed outside the form, on top of what is typed in it. */
  const change = async (name: string, values: Record<string, unknown>) => {
    await flush.current();
    const item = installedComponents(latest()).find((other) => other.name === name);
    if (!item) return;
    try {
      await write(withComponent(latest(), item.store, name, { ...item.component, ...values }));
      refresh();
    } catch (error) {
      tell(error as Error);
      throw error;
    }
  };
  const move = async (name: string, position: number) => {
    const item = installedComponents(latest()).find((other) => other.name === name);
    const field = item && positionField(infoOf(item));
    if (field) await change(name, { [field]: position });
  };
  const runAvl = async () => {
    const solver = solvers?.find((item) => item.id === AVL);
    if (!solver) return;
    try {
      await flush.current();
      const { values } = stageForm(solver, vehicle, deck.forms[AVL]);
      await unwrap(api.POST("/api/run", { body: { vehicle_id: vehicle.id, stages: [stageRequest(AVL, values)] } }));
      deck.select(AVL);
      navigate({ tab: "flight-deck", log: null });
    } catch (error) {
      tell(error as Error);
    }
  };
  const removeActive = () => remove(active);
  useKeys({ Delete: removeActive, Backspace: removeActive, Escape: () => select([]) });

  const { carried, grab } = useCarry((info, x, y) => add(info, viewer.current?.locate(x, y) ?? null));
  const presets = (vehicle.presets ?? []).flatMap((part): StoreEntry[] => {
    const info = catalog.find((entry) => entry.type === part.component.type);
    return info ? [{ ...info, group: PARTS, label: part.label, description: part.description, example: part.component, base: part.name }] : [];
  });
  const store: StoreEntry[] = [...presets, ...catalog];
  const groups = [...new Set(store.map((item) => item.group))];
  const wing = single?.component.type === "wing" ? (single.component as unknown as Wing) : null;
  const stage = { vehicle, selected: active.map((item) => item.name), onPick: pick, travel: locked ? undefined : travels(vehicle, catalog), onMove: move, handle: viewer };
  return (
    <div className="columns three hangar">
      <aside>
        <Head title="Component store" />
        {groups.map((group) => (
          <details key={group} open>
            <summary>{group}</summary>
            <ul className="rows">
              {store.filter((item) => item.group === group).map((info) => {
                const present = info.store === "mass_properties" && Boolean(vehicle.config.mass_properties);
                const free = !locked && !present;
                return (
                  <HoverCard key={info.base ?? info.type} className={free ? "row store free" : "row store"}
                    card={<ComponentCard info={info} note={locked ? "Copy this example to add components." : present ? "The vehicle has them already." : "Add it, or drag it onto the vehicle."} />}>
                    <span className="named" onPointerDown={free ? (event) => grab(event, info) : undefined}>
                      <Icon names={[info.type]} />
                      {info.label}
                    </span>
                    <button type="button" className="add" disabled={!free} aria-label={`Add ${info.label}`} onClick={() => add(info)}>
                      {present ? "Added" : "Add"}
                    </button>
                  </HoverCard>
                );
              })}
            </ul>
          </details>
        ))}
      </aside>
      <main className={carried ? (carried.over ? "drop over" : "drop") : undefined}>
        <Head title="Vehicle">
          <Library vehicle={vehicle} />
        </Head>
        <div className="stage-bar">
          <div role="group" aria-label="View">
            {Object.entries(VIEWS).map(([key, label]) => (
              <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key as StageView)}>{label}</button>
            ))}
          </div>
          {!locked && (
            <div className="actions">
              <button type="button" className="link" disabled={!canUndo} title="Undo (Ctrl+Z)" onClick={undo}>Undo</button>
              <button type="button" className="link" disabled={!canRedo} title="Redo (Ctrl+Shift+Z)" onClick={redo}>Redo</button>
            </div>
          )}
        </div>
        {view === "drawing" ? (
          <VehicleSheet {...stage} onShape={change} neutralPoint={stability?.neutral_point}>
            <StabilityBlock vehicle={vehicle} onRun={runAvl} />
          </VehicleSheet>
        ) : (
          <VehicleStage {...stage} />
        )}
        <div className="scroll">
          <div>
            {wing && <Sections key={single!.name} name={single!.name} wing={wing} locked={locked} onShape={(values) => change(single!.name, values)} />}
            <p className="hint">
              {locked
                ? "This is a reference example, so it is read-only. Copy it to edit it."
                : installed.length === 0
                  ? "An empty vehicle. Add a body from the component store to start. The store then also offers a wing and a tail sized to it."
                  : view === "drawing"
                    ? "Click a part to select it. Drag the points of a selected wing to shape it, or drag the part along the body. Shift keeps to one direction."
                    : "Click a component to select it, Ctrl+click to select several. Drag selected fins, wings or the center of gravity along the body."}
            </p>
            <PathLine path={vehicle.path} />
          </div>
          <div>
            <ul className="rows parts">
              {installed.map((item) => {
                const info = infoOf(item);
                return (
                  <HoverCard key={item.name} card={info ? <ComponentCard info={info} /> : null}>
                    <button type="button" className="row" aria-pressed={active.includes(item)}
                      onClick={(event) => pick(item.name, event.ctrlKey || event.metaKey || event.shiftKey)}>
                      <span className="named"><Icon names={[item.component.type]} />{readable(item.name)}</span>
                      <span className="mono">{componentFacts(info, item.component)}</span>
                    </button>
                  </HoverCard>
                );
              })}
            </ul>
            {(vehicle.shape.assumptions ?? []).length > 0 && (
              <details className="assumptions">
                <summary>Assumptions in this view<span>{vehicle.shape.assumptions!.length}</span></summary>
                <ul className="notes">{vehicle.shape.assumptions!.map((text) => <li key={text}>{text}</li>)}</ul>
              </details>
            )}
          </div>
        </div>
      </main>
      <aside>
        {single && (
          <ComponentEditor
            key={`${single.name} ${revision}`}
            item={single}
            info={infoOf(single)!}
            locked={locked}
            flush={flush}
            write={async (component) => {
              // A late save must not bring back a component that was removed meanwhile.
              if (namesNow().includes(single.name)) await write(withComponent(latest(), single.store, single.name, component));
            }}
            onRename={() => setRenaming(true)}
            onRemove={() => remove([single])}
          />
        )}
        {active.length > 1 && (
          <>
            <Head title={`${active.length} components`}>
              <button type="button" className="link" onClick={() => select([])}>Clear selection</button>
            </Head>
            <ul className="notes">{active.map((item) => <li key={item.name}>{readable(item.name)}</li>)}</ul>
            {!locked && (
              <div className="actions below">
                <button type="button" className="danger" title="Remove (Delete)" onClick={() => remove(active)}>
                  Remove {active.length} components
                </button>
              </div>
            )}
          </>
        )}
        {active.length === 0 && <><Head title="Values" /><p className="hint">Select a component in the view or in the list to see its values.</p></>}
      </aside>
      {carried && (
        <div className="carried" style={{ left: carried.x, top: carried.y }}>
          <Icon names={[carried.info.type]} />
          {carried.info.label}
        </div>
      )}
      {renaming && single && (
        <NameDialog title={`Rename ${single.name}`} action="Rename" initial={single.name} onClose={() => setRenaming(false)}
          submit={async (text) => {
            const name = text.replace(/[^\w-]/g, "_");
            if (name === single.name) return;
            if (installed.some((item) => item.name === name)) throw new Error(`There is already a component named ${name}.`);
            await write(withRenamed(latest(), single.store, single.name, name));
            select([name]);
          }} />
      )}
    </div>
  );
}

function ComponentCard({ info, note }: { info: ComponentInfo; note?: string | null }) {
  return (
    <>
      <h3>{info.label}</h3>
      <p>{info.description}</p>
      {note && <p className="light">{note}</p>}
    </>
  );
}

const CARRY_PX = 5;

/** Carry a component from the store. `drop` gets the place in the window where it is let go over the vehicle. */
function useCarry(drop: (info: StoreEntry, x: number, y: number) => void) {
  const [carried, setCarried] = useState<{ info: StoreEntry; x: number; y: number; over: boolean } | null>(null);
  const finish = useRef(drop);
  finish.current = drop;
  const stop = useRef<() => void>(undefined);
  useEffect(() => () => stop.current?.(), []);
  const grab = (event: React.PointerEvent, info: StoreEntry) => {
    // A finger scrolls the list instead.
    if (event.button !== 0 || event.pointerType === "touch") return;
    event.preventDefault();
    const { clientX: fromX, clientY: fromY } = event;
    let moving = false;
    const isOver = (e: PointerEvent) => Boolean(document.elementFromPoint(e.clientX, e.clientY)?.closest("main"));
    const move = (e: PointerEvent) => {
      moving ||= Math.hypot(e.clientX - fromX, e.clientY - fromY) >= CARRY_PX;
      if (moving) setCarried({ info, x: e.clientX, y: e.clientY, over: isOver(e) });
    };
    const up = (e: PointerEvent) => {
      stop.current?.();
      if (moving && isOver(e)) finish.current(info, e.clientX, e.clientY);
    };
    const key = (e: KeyboardEvent) => e.key === "Escape" && stop.current?.();
    stop.current = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", stop.current!);
      window.removeEventListener("keydown", key);
      setCarried(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", stop.current);
    window.addEventListener("keydown", key);
  };
  return { carried, grab };
}

const SAVE_DELAY_MS = 400;

function ComponentEditor(props: {
  item: Installed;
  info: ComponentInfo;
  locked: boolean;
  /** Filled in with a function that saves a pending edit at once. */
  flush: { current: () => Promise<unknown> };
  write: (component: Record<string, unknown>) => Promise<unknown>;
  onRename: () => void;
  onRemove: () => void;
}) {
  const { item, info, locked, flush, write, onRename, onRemove } = props;
  const title = item.name.replaceAll("_", " ");
  const [values, setValues] = useState(() => componentToForm(info.fields, item.component));
  const [refused, setRefused] = useState<FormErrors>({});
  const [status, setStatus] = useState("");
  // The table of sections shows the breaks of a wing.
  const shown = info.fields.filter((field) => field.name !== "breaks");
  const errors = { ...checkForm(info.fields, values), ...refused };

  // Valid edits are saved after a short pause, and at once when the editor closes.
  const pending = useRef<{ timer: ReturnType<typeof setTimeout>; save: () => Promise<void> } | null>(null);
  useEffect(() => {
    const saveNow = async () => {
      clearTimeout(pending.current?.timer);
      await pending.current?.save();
    };
    flush.current = saveNow;
    return () => void saveNow();
  }, [flush]);
  const change = (next: typeof values) => {
    setValues(next);
    setRefused({});
    if (pending.current) clearTimeout(pending.current.timer);
    pending.current = null;
    if (Object.keys(checkForm(info.fields, next)).length > 0) {
      setStatus("Not saved");
      return;
    }
    const save = () => {
      pending.current = null;
      return write(formToComponent(info.fields, next, item.component)).then(
        () => setStatus("Saved"),
        (error: ApiError) => {
          const prefix = item.store === "mass_properties" ? [item.store] : [item.store, item.name, info.type];
          const found = placeErrors(info.fields, serverErrors(error.fields ?? [], prefix));
          setRefused(Object.keys(found).length > 0 ? found : { "": error.message });
          setStatus("Not saved");
        },
      );
    };
    setStatus("Saving");
    pending.current = { timer: setTimeout(save, SAVE_DELAY_MS), save };
  };

  return (
    <section className="editor">
      <Head title={<><Icon names={[info.type]} />{title}</>}>
        <span className="status" role="status">{status}</span>
        {!locked && item.store !== "mass_properties" && <button type="button" className="link" onClick={onRename}>Rename</button>}
        {!locked && <button type="button" className="link" onClick={onRemove}>Remove</button>}
      </Head>
      {errors[""] && <p className="problem">{errors[""]}</p>}
      <form className="grid" onSubmit={(event) => event.preventDefault()}>
        <Fields fields={shown} values={values} errors={errors} disabled={locked} onChange={change} />
      </form>
    </section>
  );
}
