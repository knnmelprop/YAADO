import { useState } from "react";
import type { Wing } from "../api/client";
import { Head } from "../components/ui";
import { changesOf, sectionName } from "../scene/handles";
import { sectionProblem, sectionsOf, withSectionAdded, withSections, type Section } from "../scene/planform";

/** The sections of a wing as a table: the same points as in the drawing, to the millimeter. */
export function Sections({ name, wing, locked, onShape }: {
  name: string;
  wing: Wing;
  locked: boolean;
  onShape: (changes: Partial<Wing>) => Promise<unknown>;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const sections = sectionsOf(wing);
  const nose = wing.root_le_from_nose ?? 0;
  const last = sections.length - 1;

  const save = (changes: Partial<Wing>) => {
    setProblem(null);
    return onShape(changes).then(() => true, () => false);
  };
  const refuse = async (text: string) => {
    setProblem(text);
    return false;
  };
  /** Save other sections. Resolves to whether the wing can have them. */
  const apply = (next: Section[]): Promise<boolean> => {
    const wrong = sectionProblem(wing, next);
    return wrong ? refuse(wrong) : save(changesOf(wing, withSections(wing, next)));
  };
  const change = (index: number, values: Partial<Section>) => apply(sections.map((section, i) => (i === index ? { ...section, ...values } : section)));
  const cell = (index: number, label: string, value: number, store: (value: number) => Promise<boolean>) => (
    <Cell label={`${sectionName(index, sections.length)}, ${label}`} value={String(Number(value.toFixed(4)))} disabled={locked}
      save={(text) => {
        const number = Number(text.replace(",", "."));
        if (text === "" || !Number.isFinite(number)) return refuse("Enter a number");
        return store(number);
      }} />
  );
  return (
    <section className="sections">
      <Head title={<>Sections of {name.replaceAll("_", " ")}</>}>
        {!locked && <button type="button" className="link" onClick={() => apply(withSectionAdded(sections))}>Add section</button>}
      </Head>
      {problem && <p className="problem" role="alert">{problem}</p>}
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Section</th>
              <th scope="col" title="Distance from the root along the surface">From root&nbsp;<span>m</span></th>
              <th scope="col" title="Leading edge, measured from the nose of the vehicle">Leading edge&nbsp;<span>m</span></th>
              <th scope="col">Chord&nbsp;<span>m</span></th>
              <th scope="col" title="Dihedral from this section to the next one">Dihedral&nbsp;<span>deg</span></th>
              <th scope="col" title="Angle of the chord to the root chord; washout is negative">Twist&nbsp;<span>deg</span></th>
              <th scope="col">Airfoil</th>
              <th aria-label="Remove" />
            </tr>
          </thead>
          <tbody>
            {sections.map((section, i) => (
              <tr key={i}>
                <th scope="row">{sectionName(i, sections.length)}</th>
                <td>{i === 0 ? <span className="fixed">0</span> : cell(i, "from the root", section.from, (from) => change(i, { from }))}</td>
                <td>
                  {cell(i, "leading edge", nose + section.edge, (value) => {
                    if (i > 0) return change(i, { edge: value - nose });
                    return value < 0 ? refuse("The wing cannot be ahead of the nose") : save({ root_le_from_nose: value });
                  })}
                </td>
                <td>{cell(i, "chord", section.chord, (chord) => change(i, { chord }))}</td>
                <td>{i < last && cell(i, "dihedral", section.dihedral, (dihedral) => change(i, { dihedral }))}</td>
                <td>{i === 0 ? <span className="fixed">0</span> : cell(i, "twist", section.twist, (twist) => change(i, { twist }))}</td>
                <td className="text">
                  <Cell label={`${sectionName(i, sections.length)}, airfoil`} value={section.airfoil} disabled={locked} wide
                    save={(airfoil) => (airfoil === "" ? refuse("Enter an airfoil, such as NACA2412") : change(i, { airfoil }))} />
                </td>
                <td>
                  {!locked && i > 0 && i < last && (
                    <button type="button" className="link" aria-label={`Remove section ${i + 1}`} onClick={() => apply(sections.filter((_, other) => other !== i))}>Remove</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** An input that saves with Enter or when it is left, and goes back to the saved value with Escape. */
function Cell({ label, value, disabled, wide, save }: { label: string; value: string; disabled: boolean; wide?: boolean; save: (text: string) => Promise<boolean> }) {
  const [text, setText] = useState<string | null>(null);
  const [wrong, setWrong] = useState(false);
  const commit = async () => {
    if (text === null) return;
    const saved = text.trim() === value || (await save(text.trim()));
    setWrong(!saved);
    // The typed text stays until the saved value replaces it, or for a correction.
    if (saved) setText((now) => (now === text ? null : now));
  };
  return (
    <input aria-label={label} className={wide ? "wide-cell" : undefined} disabled={disabled} value={text ?? value} aria-invalid={wrong || undefined}
      inputMode={wide ? undefined : "decimal"} autoComplete="off" spellCheck={false}
      onFocus={(event) => event.target.select()}
      onChange={(event) => setText(event.target.value)}
      onBlur={() => void commit()}
      onKeyDown={(event) => {
        if (event.key === "Enter") void commit();
        if (event.key !== "Escape") return;
        setText(null);
        setWrong(false);
      }} />
  );
}
