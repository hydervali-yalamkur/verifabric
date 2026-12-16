import asyncio
import json
import re
import subprocess
import time
from datetime import datetime
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import sys, os

sys.path.append(os.getcwd())
from services.verifier.batfish_gate import verify_candidate_configs
from chaos.inject_fault import inject_gray_failure, clear_fault

app = FastAPI(title="VeriFabric Autonomous Control Plane")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global live state
state = {
    "status": "HEALTHY",  # HEALTHY | GRAY_FAILURE | VERIFYING | HEALED | ROLLBACK
    "active_path": ["edge-us", "core-1", "core-3", "edge-eu"],
    "rtt_ms": 0.25,
    "loss_pct": 0.0,
    "last_verification": None,
    "events": [],
    "auto_heal_enabled": True,
    "healed": False,
}
clients = set()


def log_event(level: str, message: str):
    entry = {
        "ts": datetime.now().strftime("%H:%M:%S"),
        "level": level,
        "message": message,
    }
    state["events"].insert(0, entry)
    state["events"] = state["events"][:30]
    print(f"[{entry['ts']}] [{level}] {message}")


def probe_fabric():
    """Active micro-probe from edge-us to edge-eu."""
    cmd = "docker exec clab-verifabric-edge-us ping -c 3 -i 0.1 -W 1 -I 10.0.0.1 10.0.0.6"
    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    out = proc.stdout

    loss_match = re.search(r"(\d+)% packet loss", out)
    rtt_match = re.search(r"min/avg/max = [\d.]+/([\d.]+)/[\d.]+ ms", out)

    loss = float(loss_match.group(1)) if loss_match else 100.0
    rtt = float(rtt_match.group(1)) if rtt_match else 999.0
    return rtt, loss


def build_drain_configs(prefer_south: bool = True):
    """Generate candidate FRR configs for edge-us and edge-eu."""
    overrides = {}
    north_lp = 50 if prefer_south else 200
    south_lp = 250 if prefer_south else 100

    for node in ["edge-us", "edge-eu"]:
        with open(f"topology/configs/{node}.conf") as f:
            cfg = f.read()
        cfg = re.sub(
            r"(route-map PREFER_NORTH permit 10\n set local-preference )\d+",
            rf"\g<1>{north_lp}",
            cfg,
        )
        cfg = re.sub(
            r"(route-map BACKUP_SOUTH permit 10\n set local-preference )\d+",
            rf"\g<1>{south_lp}",
            cfg,
        )
        overrides[node] = cfg
    return overrides


def apply_bgp_policy(prefer_south: bool = True):
    """Push verified BGP local-preference update live to FRR routers."""
    north_lp = 50 if prefer_south else 200
    south_lp = 250 if prefer_south else 100

    for node in ["edge-us", "edge-eu"]:
        cmd = (
            f'docker exec clab-verifabric-{node} vtysh '
            f'-c "configure terminal" '
            f'-c "route-map PREFER_NORTH permit 10" '
            f'-c "set local-preference {north_lp}" '
            f'-c "route-map BACKUP_SOUTH permit 10" '
            f'-c "set local-preference {south_lp}" '
            f'-c "end" '
            f'-c "clear ip bgp * soft"'
        )
        subprocess.run(cmd, shell=True, check=True)


async def broadcast():
    if not clients:
        return
    payload = json.dumps(state)
    dead = []
    for ws in clients:
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


async def autonomous_loop():
    consecutive_anomalies = 0
    while True:
        rtt, loss = await asyncio.to_thread(probe_fabric)
        state["rtt_ms"] = round(rtt, 2)
        state["loss_pct"] = loss

        is_anomalous = rtt > 15.0 or loss > 0.0

        if is_anomalous and not state["healed"] and state["auto_heal_enabled"]:
            consecutive_anomalies += 1
            if consecutive_anomalies >= 2:
                t0 = time.time()
                state["status"] = "GRAY_FAILURE"
                log_event("ALERT", f"Gray failure detected: RTT={rtt:.2f}ms, Loss={loss}% (BGP still UP/UP)")
                await broadcast()

                # Step 1: Formal Verification Gate (Batfish)
                state["status"] = "VERIFYING"
                log_event("VERIFY", "Generating candidate South-path drain & running Batfish formal proof...")
                await broadcast()

                candidate_cfgs = build_drain_configs(prefer_south=True)
                verif = await asyncio.to_thread(verify_candidate_configs, "topology/configs", candidate_cfgs)
                state["last_verification"] = verif

                if verif["passed"] and verif["hops"]:
                    log_event(
                        "PASS",
                        f"Batfish PASSED in {verif['verification_time_sec']}s: 0 loops, {verif['bgp_sessions_total']}/16 BGP UP. New path: {' -> '.join(verif['hops'][0])}",
                    )
                    # Step 2: Execute verified reroute
                    await asyncio.to_thread(apply_bgp_policy, True)
                    await asyncio.sleep(1.5)

                    # Step 3: Post-heal validation
                    post_rtt, post_loss = await asyncio.to_thread(probe_fabric)
                    if post_rtt < 10.0 and post_loss == 0.0:
                        total_sec = round(time.time() - t0, 2)
                        state["status"] = "HEALED"
                        state["healed"] = True
                        state["active_path"] = verif["hops"][0]
                        state["rtt_ms"] = round(post_rtt, 2)
                        state["loss_pct"] = post_loss
                        log_event("HEALED", f"Autonomous reroute complete in {total_sec}s! RTT restored to {post_rtt:.2f}ms.")
                    else:
                        state["status"] = "ROLLBACK"
                        log_event("ROLLBACK", f"Post-heal check failed (RTT={post_rtt:.2f}ms). Reverting BGP policy.")
                        await asyncio.to_thread(apply_bgp_policy, False)
                else:
                    log_event("BLOCKED", f"Batfish REJECTED candidate config: {verif}")

                consecutive_anomalies = 0
        else:
            consecutive_anomalies = 0

        await broadcast()
        await asyncio.sleep(1.0)


@app.on_event("startup")
async def startup_event():
    log_event("INFO", "VeriFabric Autonomous Control Plane started.")
    asyncio.create_task(autonomous_loop())


@app.get("/api/status")
def get_status():
    return state


@app.post("/api/chaos/inject")
async def api_inject():
    await asyncio.to_thread(inject_gray_failure)
    log_event("CHAOS", "Injected gray failure on core-1:eth2 (North backbone).")
    return {"ok": True}


@app.post("/api/chaos/clear")
async def api_clear():
    await asyncio.to_thread(clear_fault)
    await asyncio.to_thread(apply_bgp_policy, False)
    state["status"] = "HEALTHY"
    state["healed"] = False
    state["active_path"] = ["edge-us", "core-1", "core-3", "edge-eu"]
    log_event("RESET", "Cleared fault and restored primary North backbone path.")
    await broadcast()
    return {"ok": True}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        await ws.send_text(json.dumps(state))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        clients.discard(ws)

@app.get("/")
def serve_ui():
    return FileResponse("web-3d/index.html")
