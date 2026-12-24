import { useId } from "react";
import type { FieldOption, FormField } from "../api/client";
import { prettyUnit } from "../format";
import { componentToForm, type FormErrors, type FormOptions, type FormValues } from "../forms";

interface FieldsProps {
  fields: FormField[];
  values: FormValues;
  errors: FormErrors;
  options?: FormOptions;
  disabled?: boolean;
  onChange: (values: FormValues) => void;
}

/** Inputs for a list of fields: solver parameters and component fields look the same. */
export function Fields({ fields, values, errors, options = {}, disabled, onChange }: FieldsProps) {
  return fields.map((field) => {
    const value = values[field.name] ?? "";
    const change = (next: string | FormValues[]) => onChange({ ...values, [field.name]: next });
    if (field.kind === "list") {
      const records = typeof value === "string" ? [] : value;
      return (
        <RecordList key={field.name} {...{ field, records, errors, disabled }} onChange={change} />
      );
    }
    return (
      <Field
        key={field.name}
        field={field}
        value={typeof value === "string" ? value : ""}
        error={errors[field.name]}
        options={options[field.name] ?? field.options ?? undefined}
        disabled={disabled}
        onChange={change}
      />
    );
  });
}

function Field(props: {
  field: FormField;
  value: string;
  error?: string;
  options?: FieldOption[];
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const { field, value, error, options, disabled, onChange } = props;
  const id = useId();
  const common = {
    id,
    disabled,
    title: field.description || undefined,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": error ? `${id}-error` : undefined,
  };
  const choices =
    field.kind === "boolean"
      ? [
          { value: "true", label: "Yes" },
          { value: "false", label: "No" },
        ]
      : options;
  const long = field.kind === "text" || field.kind === "numbers";
  return (
    <div className={error ? "field invalid" : "field"}>
      <label htmlFor={id} title={field.description || undefined}>
        {field.label}
      </label>
      {choices ? (
        <select {...common} value={value} onChange={(event) => onChange(event.target.value)}>
          {!field.required && !(field.preselect && choices.length > 0) && (
            <option value="">{field.placeholder || "Not set"}</option>
          )}
          {value !== "" && !choices.some((choice) => choice.value === value) && <option>{value}</option>}
          {choices.map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </select>
      ) : (
        <input
          {...common}
          className={long ? "long" : undefined}
          value={value}
          inputMode={field.kind === "number" || field.kind === "integer" ? "decimal" : undefined}
          placeholder={field.placeholder || (field.required ? "" : "not set")}
          autoComplete="off"
          spellCheck={false}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
      {!choices && !(long && !field.unit) && <span className="unit">{prettyUnit(field.unit)}</span>}
      {error && (
        <p id={`${id}-error`} className="problem">
          {error}
        </p>
      )}
    </div>
  );
}

function RecordList(props: {
  field: FormField;
  records: FormValues[];
  errors: FormErrors;
  disabled?: boolean;
  onChange: (records: FormValues[]) => void;
}) {
  const { field, records, errors, disabled, onChange } = props;
  const items = field.items ?? [];
  const blank = () => componentToForm(items, Object.fromEntries(items.map((item) => [item.name, item.options?.[0]?.value ?? null])));
  return (
    <fieldset className="records" disabled={disabled}>
      <legend>{field.label}</legend>
      {records.map((record, index) => {
        const prefix = `${field.name}.${index}.`;
        const own = Object.entries(errors).filter(([name]) => name.startsWith(prefix));
        return (
          <div key={index} className="record">
            <Fields
              fields={items}
              values={record}
              errors={Object.fromEntries(own.map(([name, text]) => [name.slice(prefix.length), text]))}
              disabled={disabled}
              onChange={(next) => onChange(records.map((old, i) => (i === index ? next : old)))}
            />
            <button type="button" className="link" onClick={() => onChange(records.filter((_, i) => i !== index))}>
              Remove
            </button>
          </div>
        );
      })}
      {!disabled && (
        <button type="button" className="link" onClick={() => onChange([...records, blank()])}>
          Add one
        </button>
      )}
    </fieldset>
  );
}
