"""Independent native link-simulator and BGP control-plane contract probes."""

from __future__ import annotations

import hashlib
import json
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable


def _guest() -> None:
    from active_computeference.lab import is_guest

    from .probes import ProbeUnavailable

    if not is_guest():
        raise ProbeUnavailable("native network probes require the marked dedicated Linux VM")


def probe_ns3_link(path: Path, run: Callable) -> dict[str, Any]:
    from .probes import ProbeUnavailable, _check, _tool

    _guest()
    package = _tool("pkg-config")
    versions = run([package, "--modversion", "ns3-core", "ns3-network", "ns3-csma"], timeout=3)
    flags = run([package, "--cflags", "--libs", "ns3-core", "ns3-network", "ns3-csma"], timeout=5)
    if flags["outcome"] != "passed":
        raise ProbeUnavailable("selected native ns-3 core/network/CSMA development libraries are unavailable")
    link_flags = shlex.split(flags["stdout"])
    missing = [
        flag
        for flag in link_flags
        if flag.startswith("/") and flag.endswith(".so") and not Path(flag).is_file()
    ]
    if missing:
        raise ProbeUnavailable(
            "native ns-3 development linker prerequisites are missing: "
            + ", ".join(Path(flag).name for flag in missing)
        )
    source = path / "link-probe.cc"
    binary = path / "link-probe"
    source.write_text(r"""#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/csma-module.h"
#include <array>
#include <iostream>
using namespace ns3;
static unsigned received=0;
static bool exact=false;
static int64_t when=0;
static bool Receive(Ptr<NetDevice>,Ptr<const Packet> p,uint16_t protocol,const Address&) {
 std::array<uint8_t,128> bytes{};
 p->CopyData(bytes.data(),bytes.size());
 exact=p->GetSize()==bytes.size() && protocol==0x88b5;
 for(unsigned i=0;i<bytes.size();++i) exact=exact && bytes[i]==i;
 received++;when=Simulator::Now().GetNanoSeconds();return true;
}
int main() {
 NodeContainer nodes;nodes.Create(2);
 CsmaHelper link;link.SetChannelAttribute("DataRate",DataRateValue(DataRate("10Mbps")));
 link.SetChannelAttribute("Delay",TimeValue(MicroSeconds(10)));
 auto devices=link.Install(nodes);
 devices.Get(1)->SetReceiveCallback(MakeCallback(&Receive));
 Simulator::Schedule(MilliSeconds(1),[devices]() {
  std::array<uint8_t,128> bytes{};for(unsigned i=0;i<bytes.size();++i)bytes[i]=i;
  devices.Get(0)->Send(Create<Packet>(bytes.data(),bytes.size()),devices.Get(1)->GetAddress(),0x88b5);
 });
 auto queue=CreateObject<DropTailQueue<Packet>>();queue->SetMaxSize(QueueSize("1p"));
 bool first=queue->Enqueue(Create<Packet>(128)),second=queue->Enqueue(Create<Packet>(128));
 Simulator::Stop(MilliSeconds(5));Simulator::Run();Simulator::Destroy();
 std::cout<<"{\"received\":"<<received<<",\"exact\":"<<(exact?"true":"false")<<",\"rx_simulated_ns\":"<<when<<",\"queue_first\":"<<(first?"true":"false")<<",\"queue_second\":"<<(second?"true":"false")<<"}\n";
 return received==1 && exact && first && !second ? 0:1;
}
""")
    compiler = shutil.which("clang++") or shutil.which("c++")
    if compiler is None:
        raise ProbeUnavailable(
            "a native C++ compiler is required for the independently executed ns-3 link fixture"
        )
    compiled = run([compiler, "-std=c++20", str(source), "-o", str(binary), *link_flags], timeout=30)
    executed = run([str(binary)], timeout=5) if compiled["outcome"] == "passed" else compiled
    try:
        measured = json.loads(executed["stdout"])
    except json.JSONDecodeError:
        measured = {}
    return {
        "assertions": [
            _check(
                "native ns-3 CSMA framing preserves exact payload and protocol",
                executed["outcome"] == "passed"
                and measured.get("received") == 1
                and measured.get("exact") is True,
            ),
            _check(
                "native finite queue rejects excess packet admission",
                measured.get("queue_first") is True and measured.get("queue_second") is False,
            ),
            _check(
                "declared simulated channel latency is nonzero",
                measured.get("rx_simulated_ns", 0) > 1_000_000,
            ),
        ],
        "measurements": measured,
        "library_versions": versions["stdout"].splitlines(),
        "target_kind": "reference",
        "evidence_plane": "simulator-comparison",
        "fixture_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "scope": "independent ns-3 CSMA frame/payload and one-packet queue simulation; no physical Ethernet/Wi-Fi/BER/timing calibration",
    }


def probe_frr_routing(path: Path, run: Callable) -> dict[str, Any]:
    from .distributed import _port, _stop
    from .probes import ProbeUnavailable, _check, _tool

    _guest()
    bgpd = shutil.which("bgpd") or ("/usr/lib/frr/bgpd" if Path("/usr/lib/frr/bgpd").is_file() else None)
    if bgpd is None:
        raise ProbeUnavailable("selected FRRouting bgpd implementation is unavailable")
    vtysh = _tool("vtysh")
    run([bgpd, "--version"], timeout=3)
    ports = [_port(), _port()]
    addresses = ["127.0.0.1", "127.0.0.2"]
    processes, logs, configurations, commands = [], [], [], []
    result: dict[str, Any] = {}
    try:
        for index in range(2):
            directory = path / f"bgp-{index}"
            directory.mkdir()
            configuration = directory / "bgpd.conf"
            peer = 1 - index
            text = f"""hostname gnn-peer-{index}
log stdout
router bgp {64512 + index}
 bgp router-id 192.0.2.{index + 1}
 no bgp ebgp-requires-policy
 no bgp network import-check
 bgp allow-martian-nexthop
 timers bgp 1 3
 neighbor {addresses[peer]} remote-as {64512 + peer}
 neighbor {addresses[peer]} port {ports[peer]}
 neighbor {addresses[peer]} update-source {addresses[index]}
 neighbor {addresses[peer]} ebgp-multihop 2
 address-family ipv4 unicast
  neighbor {addresses[peer]} activate
"""
            if index == 0:
                text += "  network 198.51.100.0/24\n"
            text += " exit-address-family\n"
            configuration.write_text(text)
            (directory / "vtysh.conf").write_text("")
            configurations.append({"config": text, "sha256": hashlib.sha256(text.encode()).hexdigest()})
            log = (directory / "bgpd.log").open("w+b")
            logs.append(log)
            command = [
                bgpd,
                "-S",
                "-Z",
                "-n",
                "-f",
                str(configuration),
                "-i",
                str(directory / "pid"),
                "--vty_socket",
                str(directory),
                "-p",
                str(ports[index]),
                "-l",
                addresses[index],
                "-P",
                "0",
            ]
            commands.append(command)
            processes.append(
                subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
                )
            )
        directory = path / "bgp-1"
        prefix = [
            vtysh,
            "--vty_socket",
            str(directory),
            "--config_dir",
            str(directory),
            "-d",
            "bgpd",
            "-c",
            "show bgp ipv4 unicast 198.51.100.0/24 json",
        ]
        observations = []

        def observe() -> dict[str, Any]:
            receipt = run(prefix, timeout=3)
            try:
                route = json.loads(receipt["stdout"])
            except json.JSONDecodeError:
                route = {}
            observations.append(
                {"observed_ns": time.monotonic_ns(), "route": route, "outcome": receipt["outcome"]}
            )
            return route

        deadline = time.monotonic() + 12
        learned = {}
        while time.monotonic() < deadline:
            if any(process.poll() is not None for process in processes):
                break
            learned = observe()
            if learned.get("paths"):
                break
            time.sleep(0.15)
        learned_valid = bool(learned.get("paths")) and any(
            path.get("valid") and "64512" in str(path.get("aspath", path.get("path", "")))
            for path in learned["paths"]
        )
        _stop(processes[0])
        deadline = time.monotonic() + 8
        withdrawn = False
        while time.monotonic() < deadline:
            if not observe().get("paths"):
                withdrawn = True
                break
            time.sleep(0.15)
        result = {
            "assertions": [
                _check(
                    "native independent BGP peers transfer selected announced prefix/AS path", learned_valid
                ),
                _check(
                    "controlled peer process failure withdraws learned route", learned_valid and withdrawn
                ),
            ],
            "observations": observations,
            "configurations": configurations,
            "scope": "two disposable FRR eBGP control-plane peers on loopback/high ports with explicit allow-martian-nexthop laboratory policy, no Zebra/kernel-route mutation; no full IPv6/BGP policy or physical forwarding qualification",
        }
        return result
    finally:
        for process in processes:
            _stop(process)
        for log in logs:
            log.close()
        (path / "bgp-process-receipt.json").write_text(
            json.dumps(
                {
                    "argv": commands,
                    "executable_sha256": hashlib.sha256(Path(bgpd).read_bytes()).hexdigest(),
                    "process_returncodes": [process.returncode for process in processes],
                    "logs": {
                        f"bgp-{index}": (path / f"bgp-{index}" / "bgpd.log").read_text(errors="replace")[
                            :131072
                        ]
                        for index in range(len(logs))
                    },
                }
            )
        )
