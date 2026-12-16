# VeriFabric: Verification-Gated Autonomous Scale-Across Fabric

**VeriFabric** is a zero-cost, cloud-native **Network Digital Twin (NDT)** that autonomously detects and remediates wide-area backbone **gray failures** in under **3 seconds**—while mathematically proving every routing change is loop-free and safe via **Batfish** before touching live routers.

- **Live Interactive 3D Dashboard:** https://hydervali-yalamkur.github.io/verifabric/ *(Click **Inject Gray Failure** to watch live 3D autonomous healing in your browser)*
- **Technical Paper:** [docs/paper.md](docs/paper.md)

---

## 3D Autonomous Control Plane Preview

| Healthy Primary Backbone (North Path: 0.13 ms) | Autonomous Self-Healing Complete (South Path: 0.15 ms in 2.91 s) |
| :---: | :---: |
| ![VeriFabric Healthy](docs/assets/dashboard-healthy.png) | ![VeriFabric Healed](docs/assets/dashboard-healed.png) |

---

## 1. The Problem Statement
Modern cloud and AI scale-across backbones automate **hard failures** (fiber cuts or dead routers) using BGP and BFD. Two critical gaps remain unsolved in production:

1. **Silent Gray Failures:** A backbone link stays UP/UP in the control plane (BGP sessions remain ESTABLISHED), yet silently drops 1-5% of packets or injects 45 ms+ tail-latency spikes. Standard routing protocols are blind to this degradation.
2. **The Blast-Radius Problem in Autonomous Remediation:** Allowing AI or automation to push live BGP policy changes without formal verification risks forwarding loops, blackholes, or regional outages.

**VeriFabric's Solution:** Close the autonomous loop safely by embedding a **sub-second formal verification gate (Batfish)** directly between anomaly detection and live FRRouting policy execution, paired with post-heal validation and automatic rollback.

---

## 2. End-to-End System Architecture

```text
[Containerlab + FRRouting 6-Node eBGP Backbone (AS 65001-65104)]
        |  (Active Micro-Probes + Linux tc netem Chaos)
        v
[FastAPI Telemetry & Anomaly Detector] ---> [3D WebGL Dashboard (Three.js + WebSockets)]
        |  (Candidate BGP Local-Preference Drain)
        v
[Batfish Formal Verification Gate] --(REJECTED)--> Blocked Pre-Prod (0% Blast Radius)
        |  (PASSED: 0 Loops, 16/16 BGP UP)
        v
[Autonomous FRR Remediator + Post-Heal Validation & Auto-Rollback]
```

### Component Breakdown
- **Emulated Backbone (`topology/generate_topology.py`, `topology/verifabric.clab.yml`):** Spins up 6 real **FRRouting (FRR 10.2.1)** containers in Containerlab running eBGP across `AS 65001-65104`. Traffic prefers the North path (`local-preference 200`) with a hot-standby South path (`local-preference 100`) and core cross-links.
- **Chaos / Gray-Failure Injector (`chaos/inject_fault.py`):** Uses Linux kernel `tc netem` on `core-1:eth2` to inject `5%` packet loss and `45ms +/- 10ms` delay without dropping BGP sessions.
- **Formal Verification Gate (`services/verifier/batfish_gate.py`):** Loads candidate FRR configs into Batfish via `pybatfish` and enforces two invariants before deployment: (1) all 16 BGP sessions remain `ESTABLISHED`, and (2) `edge-us` (`10.0.0.1`) to `edge-eu` (`10.0.0.6`) reachability is `ACCEPTED` and loop-free.
- **Autonomous Control Plane (`services/remediator/controller.py`):** FastAPI + WebSocket microservice that runs the probe loop, triggers Batfish on sustained anomalies, applies verified BGP drains via `vtysh`, validates post-heal RTT (`< 10 ms`), and auto-rolls back if recovery fails.
- **3D WebGL Visualizer (`web-3d/index.html` & `docs/index.html`):** Built with Three.js and OrbitControls to animate live packet flows, highlight degraded/healed links, display Batfish proof metrics, and trigger chaos events.

---

## 3. Experimental Benchmarks

Reproducible evaluation (`benchmarks/run_benchmarks.py`, raw data in `benchmarks/results.csv`) under silent gray failures (`5%` loss, `45ms +/- 10ms` delay):

| Evaluation Track | Pre-Fault RTT | Degraded RTT | Post-Heal RTT | Formal Proof Time | Total Recovery | Safety Violations |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline A: Standard BGP/BFD** | 0.15 ms | 50.05 ms | 50.05 ms *(Unrecovered)* | N/A | Infinite | 0 |
| **Baseline B: Faulty AI Config (Safety Gate)** | - | - | **Blocked Pre-Prod** | **0.61 s** | N/A | **0** |
| **Baseline C: VeriFabric NDT (5-Trial Avg)** | 0.15 ms | 48.54 ms | **0.15 ms** | **0.62 s** | **2.77 s** | **0** |

---

## 4. Repository Structure

```text
verifabric/
├── topology/
│   ├── generate_topology.py      # Generates 6 FRR configs + Containerlab YAML
│   ├── verifabric.clab.yml       # 6-node eBGP Containerlab topology
│   └── configs/                  # FRRouting daemons & router configs
├── chaos/
│   └── inject_fault.py           # Linux tc netem gray-failure injector
├── services/
│   ├── verifier/batfish_gate.py  # Batfish formal verification gate
│   └── remediator/controller.py  # FastAPI autonomous control plane + WebSockets
├── web-3d/index.html             # Live 3D Three.js dashboard
├── benchmarks/
│   ├── run_benchmarks.py         # Automated 3-baseline benchmark suite
│   └── results.csv               # Recorded experimental results
├── docs/
│   ├── index.html                # GitHub Pages interactive 3D demo
│   ├── paper.md                  # Technical research paper manuscript
│   └── assets/                   # Dashboard screenshots
├── requirements.txt
└── README.md
```

---

## 5. Local Quick Start ($0 Stack)

### Prerequisites
- **Linux** or **macOS** (using a free [OrbStack](https://orbstack.dev/) Ubuntu VM)
- Docker, [Containerlab](https://containerlab.dev/), Python 3.11+

### 1. Deploy the Backbone & Batfish
```bash
docker run -d --name batfish -p 9997:9997 -p 9996:9996 batfish/batfish:latest
python3 topology/generate_topology.py
sudo containerlab deploy -t topology/verifabric.clab.yml
```

### 2. Run the Autonomous Control Plane & 3D UI
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn services.remediator.controller:app --host 0.0.0.0 --port 8000
```
Open `http://localhost:8000` in your browser and click **Inject Gray Failure**.

### 3. Reproduce the Benchmarks
```bash
python3 benchmarks/run_benchmarks.py
```

---

## License
MIT License — Created by **Hydervali Yalamkur**
