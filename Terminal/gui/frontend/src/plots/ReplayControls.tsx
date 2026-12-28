import type { SeriesMarker } from "../api/client";
import { useKeys } from "../keys";
import { happened, missionTime, SPEEDS } from "./replay";

/** Play and pause a flight, choose the speed, and read the mission clock. */
export function Transport(props: {
  clock: number;
  playing: boolean;
  speed: number;
  onToggle: () => void;
  onSpeed: (speed: number) => void;
}) {
  const { clock, playing, speed, onToggle, onSpeed } = props;
  useKeys({ p: onToggle });
  return (
    <div className="transport" role="group" aria-label="Replay">
      <button type="button" onClick={onToggle} title={`${playing ? "Pause" : "Play the flight"} (p)`}>
        <svg viewBox="0 0 12 12" aria-hidden="true">
          <path d={playing ? "M2 1h3v10H2zM7 1h3v10H7z" : "M2 1l9 5-9 5z"} />
        </svg>
        {playing ? "Pause" : "Play"}
      </button>
      <div className="choices">
        {SPEEDS.map((choice) => (
          <button key={choice} type="button" aria-pressed={choice === speed} aria-label={`${choice} times real time`}
            onClick={() => onSpeed(choice)}>
            {choice}×
          </button>
        ))}
      </div>
      <div className="readout-value" role="timer" aria-label="Mission time">{missionTime(clock)}</div>
    </div>
  );
}

/** All events of a flight. The ones that have happened are lit, the latest one most. */
export function EventLog({ events, clock, pick }: {
  events: SeriesMarker[];
  clock: number;
  pick: (x: number) => void;
}) {
  const count = happened(events, clock);
  return (
    <ol className="log" aria-label="Events">
      {events.map((event, index) => (
        <li key={event.label}>
          <button type="button" className={index < count ? "lit" : undefined}
            aria-current={index === count - 1 ? "step" : undefined} title="Go to this event" onClick={() => pick(event.x)}>
            {event.label} <span className="mono">{event.x.toFixed(2)} s</span>
          </button>
        </li>
      ))}
    </ol>
  );
}
