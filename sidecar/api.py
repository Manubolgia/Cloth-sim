"""api.py — warm bpy worker + local WebSocket service (Phase 2).

The front-end submits a Spec; the sidecar bakes it on a Blender instance that
stays loaded between requests (warm), streams each settled frame to the
viewport, then returns the final per-vertex metrics. One bake runs at a time;
a new ``run`` cancels the in-flight one (you iterate patterns, not frames).

Protocol (JSON text frames over ws://127.0.0.1:8765):

  client → server
    {"type":"run",     "id": "<job>", "spec": {...}}     # see contract.py
    {"type":"cancel",  "id": "<job>"}
    {"type":"presets"}                                    # list fabric presets
    {"type":"ping"}

  server → client
    {"type":"frame",   "id", "frame", "total", "vertices": [[x,y,z]...]}
    {"type":"result",  "id", "output": {...Output...}}
    {"type":"presets", "data": {...}}
    {"type":"error",   "id", "message"}
    {"type":"pong"}

Blender's bpy is not thread-safe and must run on one thread; we marshal bakes
onto a single worker thread and forward streamed frames back to the asyncio loop
through a queue.
"""
from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
import traceback
from typing import Optional

import numpy as np

from contract import Output, Spec
import calibrate

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("api")

HOST = "127.0.0.1"
PORT = 8765


# --------------------------------------------------------------------------- #
# Single-threaded bpy worker
# --------------------------------------------------------------------------- #
class Worker:
    """Owns the one thread allowed to touch bpy. Keeps Blender warm."""

    def __init__(self) -> None:
        self._jobs: "queue.Queue" = queue.Queue()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self._cancel_flag = threading.Event()
        self._solver = None  # lazily created so the module imports without bpy

    def _ensure_solver(self):
        if self._solver is None:
            from garment_core import GarmentSolver
            self._solver = GarmentSolver()
        return self._solver

    def submit(self, spec: Spec, out_q: "queue.Queue") -> None:
        """Queue a bake; cancels any currently running one first."""
        self._cancel_flag.set()  # ask the running job to stop
        self._jobs.put((spec, out_q))

    def cancel(self) -> None:
        self._cancel_flag.set()
        if self._solver is not None:
            self._solver.cancel()

    def _loop(self) -> None:
        while True:
            spec, out_q = self._jobs.get()
            self._cancel_flag.clear()
            try:
                solver = self._ensure_solver()
                solver._cancel = False

                def on_frame(frame, total, verts):
                    if self._cancel_flag.is_set():
                        solver.cancel()
                        return
                    out_q.put(("frame", frame, total, np.asarray(verts)))

                output = solver.run(spec, on_frame)
                out_q.put(("result", output))
            except Exception as exc:  # surface, never silently swallow (§8)
                log.error("bake failed: %s\n%s", exc, traceback.format_exc())
                out_q.put(("error", str(exc)))


WORKER = Worker()


# --------------------------------------------------------------------------- #
# WebSocket glue
# --------------------------------------------------------------------------- #
async def handle(ws) -> None:
    log.info("client connected")
    async for raw in ws:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            await ws.send(json.dumps({"type": "error", "message": "bad json"}))
            continue

        mtype = msg.get("type")
        if mtype == "ping":
            await ws.send(json.dumps({"type": "pong"}))
        elif mtype == "presets":
            await ws.send(json.dumps({"type": "presets", "data": calibrate.load_presets()}))
        elif mtype == "cancel":
            WORKER.cancel()
        elif mtype == "run":
            await _run_job(ws, msg)
        else:
            await ws.send(json.dumps({"type": "error", "message": f"unknown type {mtype}"}))


async def _run_job(ws, msg) -> None:
    job_id = msg.get("id", "job")
    try:
        spec = Spec.from_dict(msg["spec"])
    except Exception as exc:
        await ws.send(json.dumps({"type": "error", "id": job_id, "message": f"bad spec: {exc}"}))
        return

    out_q: "queue.Queue" = queue.Queue()
    WORKER.submit(spec, out_q)
    loop = asyncio.get_running_loop()

    while True:
        item = await loop.run_in_executor(None, out_q.get)
        kind = item[0]
        if kind == "frame":
            _, frame, total, verts = item
            await ws.send(json.dumps({
                "type": "frame", "id": job_id, "frame": frame, "total": total,
                "vertices": verts.tolist(),
            }))
        elif kind == "result":
            output: Output = item[1]
            await ws.send(json.dumps({
                "type": "result", "id": job_id, "output": output.to_dict(),
            }))
            return
        elif kind == "error":
            await ws.send(json.dumps({"type": "error", "id": job_id, "message": item[1]}))
            return


async def main() -> None:
    import websockets

    log.info("sidecar listening on ws://%s:%d", HOST, PORT)
    async with websockets.serve(handle, HOST, PORT, max_size=64 * 1024 * 1024):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("shutting down")
