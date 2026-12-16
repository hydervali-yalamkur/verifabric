import os
import shutil
import tempfile
import time
from pybatfish.client.session import Session
from pybatfish.datamodel.flow import HeaderConstraints

def verify_candidate_configs(configs_dir="topology/configs", candidate_overrides=None):
    """
    Loads FRR configs (with optional candidate overrides) into Batfish and verifies:
    1. All BGP sessions are ESTABLISHED.
    2. End-to-end reachability from edge-us (10.0.0.1) to edge-eu (10.0.0.6) is ACCEPTED (loop-free).
    """
    start = time.time()
    bf = Session(host="localhost")
    bf.set_network("verifabric")

    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_out = os.path.join(tmpdir, "configs")
        os.makedirs(cfg_out)

        # Copy base FRR configs
        for fname in os.listdir(configs_dir):
            if fname.endswith(".conf"):
                shutil.copy(os.path.join(configs_dir, fname), os.path.join(cfg_out, fname))

        # Apply any candidate config overrides
        if candidate_overrides:
            for node_name, new_cfg in candidate_overrides.items():
                with open(os.path.join(cfg_out, f"{node_name}.conf"), "w") as f:
                    f.write(new_cfg)

        bf.init_snapshot(tmpdir, name=f"snap-{int(time.time())}", overwrite=True)

        # Check 1: BGP Session Status
        bgp_df = bf.q.bgpSessionStatus().answer().frame()
        down_sessions = bgp_df[bgp_df["Established_Status"] != "ESTABLISHED"]

        # Check 2: Loop-Free Reachability (US-Edge -> EU-Edge)
        trace_df = bf.q.traceroute(
            startLocation="edge-us",
            headers=HeaderConstraints(srcIps="10.0.0.1", dstIps="10.0.0.6")
        ).answer().frame()

        traces = trace_df["Traces"].iloc[0] if not trace_df.empty else []
        accepted = any(t.disposition == "ACCEPTED" for t in traces)
        elapsed = round(time.time() - start, 2)

        passed = down_sessions.empty and accepted
        return {
            "passed": passed,
            "verification_time_sec": elapsed,
            "bgp_sessions_total": len(bgp_df),
            "bgp_sessions_down": len(down_sessions),
            "reachability_accepted": accepted,
            "hops": [[str(h.node) for h in t.hops] for t in traces] if traces else []
        }

if __name__ == "__main__":
    result = verify_candidate_configs()
    print("Batfish Verification Result:", result)
