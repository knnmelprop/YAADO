import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

export interface Choice {
  value: string;
  label: string;
  /** Heading above the choices that share it. */
  group?: string;
}

interface SelectProps {
  choices: Choice[];
  value: string;
  onChange: (value: string) => void;
  /** Edge of the button that the list lines up with. */
  align?: "left" | "right";
  /** Shown while no choice is made. */
  placeholder?: string;
  className?: string;
  id?: string;
  disabled?: boolean;
  title?: string;
  "aria-label"?: string;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
}

const TYPING_MS = 600;
const EDGE = 12;
const GAP = 4;
const MAX_HEIGHT = 380;

/** A dropdown in the style of the page. The browser's own list cannot be styled everywhere. */
export function Select({ choices, value, onChange, align = "left", placeholder = "\u00a0", className = "", ...attributes }: SelectProps) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  // The outline of the active choice is for keyboard users, as on the rest of the page.
  const [byKey, setByKey] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const typed = useRef({ text: "", at: 0 });
  const id = useId();
  const current = choices.findIndex((choice) => choice.value === value);
  const optionId = (index: number) => `${id}-${index}`;

  const show = (index: number, key: boolean) => {
    setActive(Math.max(0, index));
    setByKey(key);
    setOpen(true);
    // Safari does not focus a button on a click.
    button.current?.focus({ preventScroll: true });
  };
  const choose = (index: number) => {
    setOpen(false);
    const choice = choices[index];
    if (choice && choice.value !== value) onChange(choice.value);
  };
  /** The next choice that starts with the letters typed in a row. */
  const search = (letter: string) => {
    const now = Date.now();
    const text = (now - typed.current.at < TYPING_MS ? typed.current.text : "") + letter.toLowerCase();
    typed.current = { text, at: now };
    const from = (open ? active : current) + (text.length === 1 ? 1 : 0);
    const order = choices.map((_, step) => (Math.max(0, from) + step) % choices.length);
    return order.find((index) => choices[index]!.label.toLowerCase().startsWith(text));
  };
  const press = (event: KeyboardEvent) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const { key } = event;
    if (key === "Tab" || (key === "Escape" && open)) return setOpen(false);
    const last = choices.length - 1;
    const moves: Record<string, number> = { ArrowDown: Math.min(last, active + 1), ArrowUp: Math.max(0, active - 1), Home: 0, End: last };
    if (key === "Enter" || key === " ") {
      if (open) choose(active);
      else show(current, true);
    } else if (key in moves) {
      show(open ? moves[key]! : current, true);
    } else if (key.length === 1) {
      const found = search(key);
      if (found !== undefined) show(found, true);
    } else return;
    event.preventDefault();
  };

  const groups = [...new Set(choices.map((choice) => choice.group))];
  const option = (choice: Choice) => {
    const index = choices.indexOf(choice);
    return (
      <div key={choice.value} id={optionId(index)} role="option" aria-selected={index === current}
        className={index === active ? (byKey ? "active by-key" : "active") : undefined}
        onPointerMove={() => {
          setActive(index);
          setByKey(false);
        }}
        onClick={() => choose(index)}>
        {choice.label}
      </div>
    );
  };
  return (
    <>
      <button {...attributes} ref={button} type="button" role="combobox" className={`select ${className}`}
        disabled={attributes.disabled || choices.length === 0}
        aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? id : undefined}
        aria-activedescendant={open ? optionId(active) : undefined}
        onClick={() => (open ? setOpen(false) : show(current, false))}
        onKeyDown={press}
        // Firefox clicks a button when the space bar comes up.
        onKeyUp={(event) => event.key === " " && event.preventDefault()}
        onBlur={() => setOpen(false)}>
        <span>{choices[current]?.label ?? placeholder}</span>
        <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2 4l4 4 4-4" /></svg>
      </button>
      {open && createPortal(
        <Options id={id} label={attributes["aria-label"]} button={button} align={align} activeId={optionId(active)} onClose={() => setOpen(false)}>
          {groups.map((group, index) =>
            group === undefined ? (
              choices.filter((choice) => choice.group === undefined).map(option)
            ) : (
              <div key={group} role="group" aria-labelledby={`${id}-group-${index}`}>
                <p id={`${id}-group-${index}`}>{group}</p>
                {choices.filter((choice) => choice.group === group).map(option)}
              </div>
            ),
          )}
        </Options>,
        document.body,
      )}
    </>
  );
}

function Options(props: {
  id: string;
  label?: string;
  button: RefObject<HTMLButtonElement | null>;
  align: "left" | "right";
  activeId: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const { id, label, button, align, activeId, onClose, children } = props;
  const list = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  const [place, setPlace] = useState<CSSProperties>({ visibility: "hidden" });

  useLayoutEffect(() => {
    const anchor = button.current!.getBoundingClientRect();
    const { scrollHeight } = list.current!;
    const width = Math.max(anchor.width, list.current!.offsetWidth);
    const below = window.innerHeight - anchor.bottom - GAP - EDGE;
    const above = anchor.top - GAP - EDGE;
    const down = below >= Math.min(scrollHeight, MAX_HEIGHT) || below >= above;
    const left = align === "left" ? anchor.left : anchor.right - width;
    setPlace({
      left: Math.max(EDGE, Math.min(left, window.innerWidth - width - EDGE)),
      minWidth: anchor.width,
      maxHeight: Math.min(MAX_HEIGHT, down ? below : above),
      ...(down ? { top: anchor.bottom + GAP } : { bottom: window.innerHeight - anchor.top + GAP }),
    });
  }, [button, align]);
  useEffect(() => {
    document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest" });
  }, [activeId, place]);
  useEffect(() => {
    const leave = (event: Event) => {
      const target = event.target as Node;
      if (!list.current?.contains(target) && !button.current?.contains(target)) close.current();
    };
    // The list would stay behind when the page moves below it. A scroll can also end just after the list opened.
    const { left, top } = button.current!.getBoundingClientRect();
    const scroll = () => {
      const now = button.current?.getBoundingClientRect();
      if (now?.left !== left || now.top !== top) close.current();
    };
    const resize = () => close.current();
    window.addEventListener("pointerdown", leave, true);
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", resize);
    return () => {
      window.removeEventListener("pointerdown", leave, true);
      window.removeEventListener("scroll", scroll, true);
      window.removeEventListener("resize", resize);
    };
  }, [button]);
  return (
    // The button keeps the focus, so that the keys work on.
    <div ref={list} id={id} role="listbox" aria-label={label} className="options" style={place} onMouseDown={(event) => event.preventDefault()}>
      {children}
    </div>
  );
}
