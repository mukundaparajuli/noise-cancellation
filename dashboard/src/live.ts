import { useEffect, useState } from "react";
import type { Live } from "./api";

/** Single WebSocket to the control service, auto-reconnecting. Never blocks the engine (service is out of the audio path). */
export function useLive(): { live: Live | null; connected: boolean } {
  const [live, setLive] = useState<Live | null>(null);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    let ws: WebSocket | null = null,
      timer: number,
      closed = false;
    const open = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws`);
      ws.onopen = () => setConnected(true);
      ws.onmessage = (m) =>
        setLive((prev) => {
          const d = JSON.parse(m.data) as Live;
          return {
            ...d,
            wave: d.wave ?? prev?.wave,
            spectrum: d.spectrum ?? prev?.spectrum,
          };
        });
      ws.onclose = () => {
        setConnected(false);
        if (!closed) timer = window.setTimeout(open, 1000);
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, []);
  return { live, connected };
}
