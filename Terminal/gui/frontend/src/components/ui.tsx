import { useEffect, useRef, useState, type ReactNode } from "react";
import { toggleMode, useMode } from "../theme";

export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 870 840" role="img" aria-label="YAADO">
      <path fill="#f0f" d="M0 0h870v840H0z" />
      <path d="M126 202H268L288 291H313L333 202H475L375 644H231L291 385H167Z" />
      <path fillRule="evenodd" d="M574 203H646L745 643H698L675 542H545L523 643H475ZM610 257L665 501H555Z" />
    </svg>
  );
}

export function ModeButton() {
  const dark = useMode() === "dark";
  const label = dark ? "Switch to light mode" : "Switch to dark mode";
  return (
    <button type="button" className="icon" aria-label={label} title={`${label} (d)`} onClick={toggleMode}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        {dark ? (
          <>
            <circle cx="12" cy="12" r="4.2" />
            <path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8" />
          </>
        ) : (
          <path d="M20 14.2A8.2 8.2 0 0 1 9.8 4 8.2 8.2 0 1 0 20 14.2Z" />
        )}
      </svg>
    </button>
  );
}

/** A panel heading below a heavy rule, with its actions on the right. */
export function Head({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className="head">
      <h2>{title}</h2>
      {children && <div className="actions">{children}</div>}
    </div>
  );
}

const URL_PATTERN = /(https?:\/\/[^\s<>[\]'"]+[^\s<>[\]'".,;:)])/;

/** First sentence of a readiness message, without its address. */
export function shortReason(message: string): string {
  return message.split(/\.\s|: http/)[0]!.replace(/https?:\S+/, "").slice(0, 90);
}

/** Text from a solver, with its addresses as links. */
export function LinkedText({ text }: { text: string }) {
  return text.split(URL_PATTERN).map((part, index) =>
    index % 2 ? (
      <a key={index} href={part} target="_blank" rel="noreferrer">
        installation guide
      </a>
    ) : (
      part
    ),
  );
}

function Dialog({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-label={label}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
    >
      <div className="dialog-body">{children}</div>
    </dialog>
  );
}

/** One of a few ways to do something, with what it means. */
export interface Choice<T extends string> {
  value: T;
  label: string;
  text: string;
}

/** Ask for a name, and for one of `choices` if there are any. `submit` may throw; its message is then shown below the input. */
export function NameDialog<T extends string = never>(props: {
  title: string;
  initial: string;
  action: string;
  choices?: Choice<T>[];
  submit: (name: string, choice: T) => Promise<unknown>;
  onClose: () => void;
}) {
  const { title, initial, action, choices = [], submit, onClose } = props;
  const [name, setName] = useState(initial);
  const [chosen, setChosen] = useState(choices[0]?.value);
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <Dialog label={title} onClose={onClose}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit(name.trim(), chosen!).then(onClose, (error: Error) => setProblem(error.message));
        }}
      >
        <h2>{title}</h2>
        <input
          className="wide"
          aria-label="Name"
          value={name}
          autoFocus
          onFocus={(event) => event.target.select()}
          onChange={(event) => setName(event.target.value)}
        />
        {choices.length > 0 && (
          <div className="choices" role="radiogroup" aria-label="Start from">
            {choices.map(({ value, label, text }) => (
              <label key={value} className="row">
                <input type="radio" name="choice" checked={value === chosen} onChange={() => setChosen(value)} />
                <span>{label}<small>{text}</small></span>
              </label>
            ))}
          </div>
        )}
        {problem && <p className="problem" role="alert">{problem}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>Cancel</button>
          <button type="submit" className="primary" disabled={!name.trim()}>{action}</button>
        </div>
      </form>
    </Dialog>
  );
}

export function ConfirmDialog(props: {
  title: string;
  text: string;
  action: string;
  confirm: () => void;
  onClose: () => void;
}) {
  const { title, text, action, confirm, onClose } = props;
  return (
    <Dialog label={title} onClose={onClose}>
      <h2>{title}</h2>
      <p>{text}</p>
      <div className="actions">
        <button type="button" autoFocus onClick={onClose}>Keep it</button>
        <button
          type="button"
          className="danger"
          onClick={() => {
            confirm();
            onClose();
          }}
        >
          {action}
        </button>
      </div>
    </Dialog>
  );
}

export { Dialog };
