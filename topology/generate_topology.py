import os

os.makedirs("topology/configs", exist_ok=True)

# 1. Shared FRR daemons file (enable bgpd)
daemons_cfg = """bgpd=yes
ospfd=no
zebra=yes
vtysh_enable=yes
zebra_options="  -A 127.0.0.1 -s 90000000"
bgpd_options="   -A 127.0.0.1"
"""
with open("topology/configs/daemons", "w") as f:
    f.write(daemons_cfg)

# 2. Router definitions (Node -> ASN, Loopback, Interfaces, BGP Neighbors)
routers = {
    "edge-us": {
        "asn": 65001,
        "lo": "10.0.0.1/32",
        "intfs": [("eth1", "10.1.1.1/30"), ("eth2", "10.1.2.1/30")],
        "neighbors": [
            ("10.1.1.2", 65101, "PREFER_NORTH"),
            ("10.1.2.2", 65102, "BACKUP_SOUTH"),
        ],
        "route_maps": """route-map PREFER_NORTH permit 10
 set local-preference 200
!
route-map BACKUP_SOUTH permit 10
 set local-preference 100
!""",
    },
    "core-1": {
        "asn": 65101,
        "lo": "10.0.0.2/32",
        "intfs": [("eth1", "10.1.1.2/30"), ("eth2", "10.1.3.1/30"), ("eth3", "10.1.5.1/30")],
        "neighbors": [("10.1.1.1", 65001, None), ("10.1.3.2", 65103, None), ("10.1.5.2", 65102, None)],
        "route_maps": "",
    },
    "core-2": {
        "asn": 65102,
        "lo": "10.0.0.3/32",
        "intfs": [("eth1", "10.1.2.2/30"), ("eth2", "10.1.4.1/30"), ("eth3", "10.1.5.2/30")],
        "neighbors": [("10.1.2.1", 65001, None), ("10.1.4.2", 65104, None), ("10.1.5.1", 65101, None)],
        "route_maps": "",
    },
    "core-3": {
        "asn": 65103,
        "lo": "10.0.0.4/32",
        "intfs": [("eth1", "10.1.3.2/30"), ("eth2", "10.1.6.1/30"), ("eth3", "10.1.8.1/30")],
        "neighbors": [("10.1.3.1", 65101, None), ("10.1.6.2", 65002, None), ("10.1.8.2", 65104, None)],
        "route_maps": "",
    },
    "core-4": {
        "asn": 65104,
        "lo": "10.0.0.5/32",
        "intfs": [("eth1", "10.1.4.2/30"), ("eth2", "10.1.7.1/30"), ("eth3", "10.1.8.2/30")],
        "neighbors": [("10.1.4.1", 65102, None), ("10.1.7.2", 65002, None), ("10.1.8.1", 65103, None)],
        "route_maps": "",
    },
    "edge-eu": {
        "asn": 65002,
        "lo": "10.0.0.6/32",
        "intfs": [("eth1", "10.1.6.2/30"), ("eth2", "10.1.7.2/30")],
        "neighbors": [
            ("10.1.6.1", 65103, "PREFER_NORTH"),
            ("10.1.7.1", 65104, "BACKUP_SOUTH"),
        ],
        "route_maps": """route-map PREFER_NORTH permit 10
 set local-preference 200
!
route-map BACKUP_SOUTH permit 10
 set local-preference 100
!""",
    },
}

for name, r in routers.items():
    lines = [
        "frr version 10.2",
        "frr defaults traditional",
        f"hostname {name}",
        "no ipv6 forwarding",
        "!",
        "interface lo",
        f" ip address {r['lo']}",
        "!",
    ]
    for intf, ip in r["intfs"]:
        lines += [f"interface {intf}", f" ip address {ip}", "!"]

    lines += [
        f"router bgp {r['asn']}",
        f" bgp router-id {r['lo'].split('/')[0]}",
        " no bgp ebgp-requires-policy",
        " bgp bestpath as-path multipath-relax",
    ]
    for peer_ip, peer_asn, _ in r["neighbors"]:
        lines.append(f" neighbor {peer_ip} remote-as {peer_asn}")
        lines.append(f" neighbor {peer_ip} timers 3 9")

    lines += [
        " !",
        " address-family ipv4 unicast",
        f"  network {r['lo']}",
    ]
    for peer_ip, _, rmap in r["neighbors"]:
        if rmap:
            lines.append(f"  neighbor {peer_ip} route-map {rmap} in")
    lines += [" exit-address-family", "!"]

    if r["route_maps"]:
        lines.append(r["route_maps"])
    lines.append("line vty\n!")

    with open(f"topology/configs/{name}.conf", "w") as f:
        f.write("\n".join(lines) + "\n")

# 3. Containerlab YAML
clab_yml = """name: verifabric

topology:
  defaults:
    kind: linux
    image: quay.io/frrouting/frr:10.2.1
  nodes:
    edge-us:
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/edge-us.conf:/etc/frr/frr.conf
    core-1:
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/core-1.conf:/etc/frr/frr.conf
    core-2:
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/core-2.conf:/etc/frr/frr.conf
    core-3:
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/core-3.conf:/etc/frr/frr.conf
    core-4:
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/core-4.conf:/etc/frr/frr.conf
    edge-eu:
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/edge-eu.conf:/etc/frr/frr.conf

  links:
    - endpoints: ["edge-us:eth1", "core-1:eth1"]
    - endpoints: ["edge-us:eth2", "core-2:eth1"]
    - endpoints: ["core-1:eth2", "core-3:eth1"]
    - endpoints: ["core-2:eth2", "core-4:eth1"]
    - endpoints: ["core-1:eth3", "core-2:eth3"]
    - endpoints: ["core-3:eth3", "core-4:eth3"]
    - endpoints: ["core-3:eth2", "edge-eu:eth1"]
    - endpoints: ["core-4:eth2", "edge-eu:eth2"]
"""

with open("topology/verifabric.clab.yml", "w") as f:
    f.write(clab_yml)

print("Generated topology/verifabric.clab.yml and 6 FRR configs cleanly.")
