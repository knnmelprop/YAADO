import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const DELAY_MS = 250;
const GAP = 12;

/** A list item that explains itself in a card beside it, on hover or keyboard focus. */
export function HoverCard({ card, className, children }: { card: ReactNode; className?: string; children: ReactNode }) {
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const item = useRef<HTMLLIElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const id = useId();
  const show = () => setAnchor(item.current?.getBoundingClientRect() ?? null);
  const hide = () => {
    clearTimeout(timer.current);
    setAnchor(null);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!anchor) return;
    // The card would stay behind when the list scrolls.
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  }, [anchor]);
  return (
    <li
      ref={item}
      className={className}
      aria-describedby={anchor ? id : undefined}
      onPointerEnter={(event) => {
        if (event.pointerType === "touch") return;
        clearTimeout(timer.current);
        timer.current = setTimeout(show, DELAY_MS);
      }}
      onPointerLeave={hide}
      onPointerDown={hide}
      onFocus={(event) => event.target.matches(":focus-visible") && show()}
      onBlur={hide}
    >
      {children}
      {anchor && createPortal(<Card id={id} anchor={anchor}>{card}</Card>, document.body)}
    </li>
  );
}

function Card({ id, anchor, children }: { id: string; anchor: DOMRect; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState({ left: anchor.right + GAP, top: anchor.top });
  useLayoutEffect(() => {
    const { width, height } = box.current!.getBoundingClientRect();
    const right = anchor.right + GAP;
    const beside = right + width <= window.innerWidth - GAP;
    const left = beside ? right : Math.max(GAP, Math.min(anchor.left, window.innerWidth - width - GAP));
    const top = beside ? anchor.top : anchor.bottom + GAP / 2;
    setPlace({ left, top: Math.max(GAP, Math.min(top, window.innerHeight - height - GAP)) });
  }, [anchor]);
  return (
    <div ref={box} id={id} role="tooltip" className="card" style={place}>
      {children}
    </div>
  );
}
