import { useCallback, useState } from "react";
import type { SolverInfo, VehicleDetail } from "../api/client";
import { checkForm, defaultValues, refreshChoices, type FormErrors, type FormOptions, type FormValues } from "../forms";

export interface Stage {
  key: number;
  solverId: string;
  values: FormValues;
}

/** What the user set up on the Flight Deck. It outlives a change of tab. */
export function useDeck() {
  const [solverId, setSolverId] = useState<string | null>(null);
  const [forms, setForms] = useState<Record<string, FormValues>>({});
  const [errors, setErrors] = useState<FormErrors>({});
  const [pipeline, setPipeline] = useState<Stage[]>([]);
  // Key of the stage whose form is shown in place of the selected solver's own.
  const [open, setOpen] = useState<number | null>(null);

  const openStage = useCallback((key: number | null) => {
    setOpen(key);
    setErrors({});
  }, []);
  const select = useCallback((id: string) => {
    setSolverId(id);
    openStage(null);
  }, [openStage]);
  const edit = (id: string, values: FormValues) => {
    setForms((old) => ({ ...old, [id]: values }));
    setErrors({});
  };
  const editStage = (key: number, values: FormValues) => {
    setPipeline((old) => old.map((item) => (item.key === key ? { ...item, values } : item)));
    setErrors({});
  };
  const stage = (id: string, values: FormValues) =>
    setPipeline((old) => [...old, { key: Math.max(0, ...old.map((item) => item.key)) + 1, solverId: id, values }]);
  const unstage = (key: number) => {
    setPipeline((old) => old.filter((item) => item.key !== key));
    if (key === open) openStage(null);
  };
  const clear = () => {
    setPipeline([]);
    if (open !== null) openStage(null);
  };
  return { solverId, select, forms, edit, errors, setErrors, pipeline, stage, unstage, clear, open, openStage, editStage };
}

export type Deck = ReturnType<typeof useDeck>;

/** Choices that a vehicle offers for a solver's parameters. */
export function optionsFor(vehicle: VehicleDetail, solverId: string): FormOptions {
  return vehicle.solvers.find((item) => item.solver_id === solverId)?.options ?? {};
}

/** Contents of a solver's form on a vehicle, and what is wrong with them. Without saved values, the defaults. */
export function stageForm(solver: SolverInfo, vehicle: VehicleDetail, saved?: FormValues) {
  const options = optionsFor(vehicle, solver.id);
  const values = saved ? refreshChoices(solver.parameters, saved, options) : defaultValues(solver.parameters, options);
  return { options, values, errors: checkForm(solver.parameters, values) };
}

/** Request body of a stage: solver parameters are plain text. */
export function stageRequest(solverId: string, values: FormValues) {
  const params = Object.entries(values).filter((entry): entry is [string, string] => typeof entry[1] === "string");
  return { solver_id: solverId, params: Object.fromEntries(params) };
}
