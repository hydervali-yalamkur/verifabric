import subprocess
import sys

def run_cmd(cmd):
    subprocess.run(cmd, shell=True, check=True)

def inject_gray_failure(node="clab-verifabric-core-1", intf="eth2", loss="5%", delay="45ms", jitter="10ms"):
    print(f"[CHAOS] Injecting gray failure on {node}:{intf} (loss={loss}, delay={delay} ±{jitter})...")
    cmd = f"docker exec {node} tc qdisc replace dev {intf} root netem loss {loss} delay {delay} {jitter}"
    run_cmd(cmd)
    print("[CHAOS] Fault active. BGP remains UP/UP while data plane degrades.")

def clear_fault(node="clab-verifabric-core-1", intf="eth2"):
    print(f"[CHAOS] Clearing fault on {node}:{intf}...")
    cmd = f"docker exec {node} tc qdisc del dev {intf} root 2>/dev/null || true"
    run_cmd(cmd)
    print("[CHAOS] Link restored to healthy baseline.")

if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "inject"
    if action == "inject":
        inject_gray_failure()
    elif action == "clear":
        clear_fault()
    else:
        print("Usage: python3 chaos/inject_fault.py [inject|clear]")
