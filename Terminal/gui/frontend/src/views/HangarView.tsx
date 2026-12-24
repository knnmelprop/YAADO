import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ApiError, ComponentInfo, VehicleDetail } from "../api/client";
import { useComponents, useVehicle, useVehicleActions, useVehicles } from "../api/queries";
import { Fields } from "../components/Fields";
import { ConfirmDialog, Head, NameDialog } from "../components/ui";
import { checkForm, componentToForm, formToComponent, freeName, serverErrors, type FormErrors } from "../forms";
import { useSession } from "../session";
import { VehicleList } from "./VehicleList";
import { VehicleStage } from "./VehicleStage";
import { componentFacts, installedComponents, withComponent, withRenamed, type Installed } from "./vehicles";

/** Workshop: component store on the left, the vehicle in the middle, all vehicles on the right. */
export function HangarView() {
  const { route, navigate } = useSession();
  const { data: vehicle, error } = useVehicle(route.vehicle);
  const { data: catalog } = useComponents();
  if (error) return <p className="problem">{error.message}</p>;
  if (!vehicle || !catalog) return null;
  return (
    <div className="columns three">
      <Workshop key={vehicle.id} vehicle={vehicle} catalog={catalog} />
      <aside>
        <Head title="Hangar" />
        <Library vehicle={vehicle} />
        <VehicleList onOpen={(id) => navigate({ vehicle: id })} />
      </aside>
    </div>
  );
}

type Asking = "copy" | "new" | "rename" | "delete" | null;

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
      <div className="tools">
        <button type="button" onClick={() => setAsking("new")}>New</button>
        <button type="button" onClick={() => setAsking("copy")}>Copy</button>
        <button type="button" disabled={vehicle.read_only} onClick={() => setAsking("rename")}>Rename</button>
        <button type="button" disabled={vehicle.read_only} onClick={() => setAsking("delete")}>Delete</button>
      </div>
      {asking === "new" && (
        <NameDialog title="New vehicle" action="Create" initial={freeName("Vehicle", names)} onClose={close}
          submit={async (text) => show(await create.mutateAsync({ name: text }))} />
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

function Workshop({ vehicle, catalog }: { vehicle: VehicleDetail; catalog: ComponentInfo[] }) {
  const { navigate, notify } = useSession();
  const client = useQueryClient();
  const { save, create } = useVehicleActions();
  const { data: vehicles } = useVehicles();
  const installed = installedComponents(vehicle.config);
  const [selected, setSelected] = useState<string | null>(installed[0]?.name ?? null);
  const [renaming, setRenaming] = useState(false);
  const [copying, setCopying] = useState(false);
  const active = installed.find((item) => item.name === selected) ?? installed[0];
  const locked = vehicle.read_only;

  /** The vehicle with every edit so far, also those that this render does not show yet. */
  const latest = useCallback(
    () => client.getQueryData<VehicleDetail>(["vehicle", vehicle.id])?.config ?? vehicle.config,
    [client, vehicle],
  );
  const write = useCallback(
    (config: VehicleDetail["config"]) => save.mutateAsync({ id: vehicle.id, config }),
    [save.mutateAsync, vehicle.id],
  );
  const tell = (error: Error) => notify(error.message);

  const add = (info: ComponentInfo) => {
    const config = latest();
    const base = info.type === "axisymmetric_body" ? "fuselage" : info.type;
    const name = info.store === "mass_properties" ? info.store : freeName(base, installedComponents(config).map((i) => i.name));
    write(withComponent(config, info.store, name, { ...info.example })).then(() => setSelected(name), tell);
  };
  const remove = ({ store, name }: Installed) => {
    write(withComponent(latest(), store, name, null)).then(() => setSelected(null), tell);
  };

  const groups = [...new Set(catalog.map((item) => item.group))];
  return (
    <>
      <aside>
        <Head title="Component store" />
        {groups.map((group) => (
          <details key={group} open>
            <summary>{group}</summary>
            <ul className="rows">
              {catalog.filter((item) => item.group === group).map((info) => {
                const present = info.store === "mass_properties" && Boolean(vehicle.config.mass_properties);
                return (
                  <li key={info.type}>
                    <button type="button" className="row" disabled={locked || present} onClick={() => add(info)}
                      title={present ? "The vehicle has them already" : `Add to ${vehicle.config.name}`}>
                      <span>{info.label}</span>
                      <span>{present ? "added" : "Add"}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </details>
        ))}
      </aside>
      <main>
        <Head title="Vehicle">
          {locked ? (
            <button type="button" className="primary" onClick={() => setCopying(true)}>Copy to edit</button>
          ) : (
            <button type="button" onClick={() => navigate({ tab: "flight-deck", log: null })}>Open in Flight Deck</button>
          )}
        </Head>
        {locked && <p className="hint">This is a reference example, so it is read-only.</p>}
        <VehicleStage vehicle={vehicle} highlight={installed.length > 1 ? active?.name : null} />
        {(vehicle.shape.assumptions ?? []).length > 0 && (
          <details className="assumptions">
            <summary>Assumptions in this view<span>{vehicle.shape.assumptions!.length}</span></summary>
            <ul className="notes">{vehicle.shape.assumptions!.map((text) => <li key={text}>{text}</li>)}</ul>
          </details>
        )}
        <ul className="rows parts">
          {installed.map((item) => {
            const info = catalog.find((entry) => entry.type === item.component.type);
            return (
              <li key={item.name}>
                <button type="button" className="row" aria-pressed={item.name === active?.name} onClick={() => setSelected(item.name)}>
                  <span>{item.name.replaceAll("_", " ")}</span>
                  <span className="mono">{componentFacts(info, item.component)}</span>
                </button>
              </li>
            );
          })}
        </ul>
        {installed.length === 0 && <p className="hint">An empty vehicle. Add a body from the component store to start.</p>}
        {active && (
          <ComponentEditor
            key={active.name}
            item={active}
            info={catalog.find((entry) => entry.type === active.component.type)!}
            locked={locked}
            write={(component) => write(withComponent(latest(), active.store, active.name, component))}
            onRename={() => setRenaming(true)}
            onRemove={() => remove(active)}
          />
        )}
      </main>
      {renaming && active && (
        <NameDialog title={`Rename ${active.name}`} action="Rename" initial={active.name} onClose={() => setRenaming(false)}
          submit={async (text) => {
            const name = text.replace(/[^\w-]/g, "_");
            if (name === active.name) return;
            if (installed.some((item) => item.name === name)) throw new Error(`There is already a component named ${name}.`);
            await write(withRenamed(latest(), active.store, active.name, name));
            setSelected(name);
          }} />
      )}
      {copying && (
        <NameDialog title={`Copy ${vehicle.config.name}`} action="Copy" onClose={() => setCopying(false)}
          initial={freeName(`${vehicle.config.name}_copy`, (vehicles ?? []).map((item) => item.name))}
          submit={async (name) => navigate({ vehicle: (await create.mutateAsync({ name, copy_of: vehicle.id })).id })} />
      )}
    </>
  );
}

const SAVE_DELAY_MS = 400;

function ComponentEditor(props: {
  item: Installed;
  info: ComponentInfo;
  locked: boolean;
  write: (component: Record<string, unknown>) => Promise<unknown>;
  onRename: () => void;
  onRemove: () => void;
}) {
  const { item, info, locked, write, onRename, onRemove } = props;
  const title = item.name.replaceAll("_", " ");
  const [values, setValues] = useState(() => componentToForm(info.fields, item.component));
  const [refused, setRefused] = useState<FormErrors>({});
  const [status, setStatus] = useState("");
  const errors = { ...checkForm(info.fields, values), ...refused };

  // Valid edits are saved after a short pause, and at once when the editor closes.
  const pending = useRef<{ timer: ReturnType<typeof setTimeout>; save: () => void } | null>(null);
  useEffect(
    () => () => {
      if (!pending.current) return;
      clearTimeout(pending.current.timer);
      pending.current.save();
    },
    [],
  );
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
      write(formToComponent(info.fields, next, item.component)).then(
        () => setStatus("Saved"),
        (error: ApiError) => {
          const prefix = item.store === "mass_properties" ? [item.store] : [item.store, item.name, info.type];
          const found = serverErrors(error.fields ?? [], prefix);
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
      <Head title={<>{title} {title !== info.label.toLowerCase() && <span className="light">{info.label}</span>}</>}>
        <span className="status" role="status">{status}</span>
        {!locked && item.store !== "mass_properties" && <button type="button" className="link" onClick={onRename}>Rename</button>}
        {!locked && <button type="button" className="link" onClick={onRemove}>Remove</button>}
      </Head>
      {errors[""] && <p className="problem">{errors[""]}</p>}
      <form className="grid" onSubmit={(event) => event.preventDefault()}>
        <Fields fields={info.fields} values={values} errors={errors} disabled={locked} onChange={change} />
      </form>
    </section>
  );
}
