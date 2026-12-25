import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { RunStatus } from "./client";

const RETRY_MS = 1500;

/** The run in progress or the last one, kept current over the WebSocket. */
export function useRun(): { run: RunStatus | null; connected: boolean } {
  const client = useQueryClient();
  const [run, setRun] = useState<RunStatus | null>(null);
  const [connected, setConnected] = useState(true);

  useEffect(() => {
    let socket: WebSocket;
    let retry: ReturnType<typeof setTimeout>;
    let done = false;
    const connect = () => {
      const scheme = window.location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${window.location.host}/api/run/live`);
      socket.onopen = () => setConnected(true);
      socket.onmessage = (event: MessageEvent<string>) => setRun(JSON.parse(event.data) as RunStatus);
      socket.onclose = () => {
        if (done) return;
        setConnected(false);
        retry = setTimeout(connect, RETRY_MS);
      };
    };
    connect();
    return () => {
      done = true;
      clearTimeout(retry);
      socket.close();
    };
  }, []);

  // A finished stage leaves a new folder in FlightLogs.
  const saved = run?.stages.filter((stage) => stage.log_id).length ?? 0;
  useEffect(() => {
    if (saved > 0) void client.invalidateQueries({ queryKey: ["flightlogs"] });
  }, [client, run?.id, saved]);

  return { run, connected };
}
