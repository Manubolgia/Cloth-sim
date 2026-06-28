// WebSocket client for the Python sidecar (PLAN §2, Phase 2).
// Submit a Spec, receive streamed frames + final metrics. Auto-reconnects.

import type { ClientMessage, ServerMessage, Spec, Output, Vec3, Fabric } from '../contract';

export type SimEvents = {
  onFrame?: (frame: number, total: number, vertices: Vec3[]) => void;
  onResult?: (output: Output) => void;
  onError?: (message: string) => void;
  onStatus?: (status: ConnStatus) => void;
};

export type ConnStatus = 'connecting' | 'open' | 'closed';

const SIDECAR_URL = 'ws://127.0.0.1:8765';

export class SidecarClient {
  private ws: WebSocket | null = null;
  private status: ConnStatus = 'closed';
  private events: SimEvents = {};
  private currentJob: string | null = null;
  private reconnectTimer: number | null = null;
  private presetResolvers: ((p: Record<string, Fabric>) => void)[] = [];

  constructor(private url: string = SIDECAR_URL) {}

  connect(events: SimEvents = {}) {
    this.events = { ...this.events, ...events };
    this.open();
  }

  private open() {
    this.setStatus('connecting');
    const ws = new WebSocket(this.url);
    this.ws = ws;

    ws.onopen = () => this.setStatus('open');
    ws.onclose = () => {
      this.setStatus('closed');
      this.scheduleReconnect();
    };
    ws.onerror = () => ws.close();
    ws.onmessage = (ev) => this.dispatch(JSON.parse(ev.data) as ServerMessage);
  }

  private scheduleReconnect() {
    if (this.reconnectTimer != null) return;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.open();
    }, 1500);
  }

  private setStatus(s: ConnStatus) {
    this.status = s;
    this.events.onStatus?.(s);
  }

  private dispatch(msg: ServerMessage) {
    switch (msg.type) {
      case 'frame':
        if (msg.id === this.currentJob) this.events.onFrame?.(msg.frame, msg.total, msg.vertices);
        break;
      case 'result':
        if (msg.id === this.currentJob) this.events.onResult?.(msg.output);
        break;
      case 'error':
        this.events.onError?.(msg.message);
        break;
      case 'presets':
        this.presetResolvers.splice(0).forEach((r) => r(msg.data));
        break;
      case 'pong':
        break;
    }
  }

  private send(m: ClientMessage) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(m));
  }

  /** Submit a simulation. Returns the job id used to correlate frames. */
  run(spec: Spec): string {
    const id = `job-${Date.now()}`;
    this.currentJob = id;
    this.send({ type: 'run', id, spec });
    return id;
  }

  cancel() {
    if (this.currentJob) this.send({ type: 'cancel', id: this.currentJob });
  }

  presets(): Promise<Record<string, Fabric>> {
    return new Promise((resolve) => {
      this.presetResolvers.push(resolve);
      this.send({ type: 'presets' });
    });
  }

  getStatus(): ConnStatus {
    return this.status;
  }
}

export const sidecar = new SidecarClient();
