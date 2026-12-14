"""Read-only Windows equipment discovery, isolated from the ASIAIR puller."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from host.asiair.discovery import ASIAIR_GATEWAY, netbios_names
from host.asiair.names import ASIAIR_SHARES, is_asiair_ssid, subnet_hosts
from host.platform.windows import parse_wifi_ssid
from host.platform.windows_firewall import probe_executable

SMB = 445
DISCOVERY = 4720
API = (4400, 4700)
VIRTUAL = re.compile(
    r"virtual|vpn|hyper-v|vethernet|wsl|vast|docker|wintun|wireguard|tap-|tailscale|loopback|vmware|virtualbox",
    re.I,
)
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)


@dataclass(frozen=True)
class Adapter:
    ip: ipaddress.IPv4Interface
    index: int
    gateway: str
    metric: int
    wifi: bool

    def contains(self, host: str) -> bool:
        try:
            addr = ipaddress.IPv4Address(host)
        except ValueError:
            return False
        lan = self.ip.network
        return addr in lan and addr not in {self.ip.ip, lan.broadcast_address, lan.network_address}


def select_adapters(rows: list[dict], ssid: str | None) -> list[Adapter]:
    adapters = []
    for row in rows:
        if VIRTUAL.search(f"{row.get('name', '')} {row.get('description', '')}"):
            continue
        try:
            ip = ipaddress.IPv4Interface(f"{row['ip']}/{row['prefix']}")
            if ip.ip.is_loopback or ip.ip.is_link_local or ip.ip.is_unspecified or ip.ip.is_multicast:
                continue
            gateway = str(ipaddress.IPv4Address(row["gateway"])) if row.get("gateway") else ""
            adapters.append(Adapter(ip, int(row["index"]), gateway, int(row["metric"]), bool(row["wifi"])))
        except (KeyError, TypeError, ValueError):
            continue
    def priority(adapter: Adapter) -> tuple[bool, bool, int, int]:
        known_hotspot = is_asiair_ssid(ssid) or (not ssid and adapter.gateway == ASIAIR_GATEWAY)
        return not (known_hotspot and adapter.wifi), not adapter.gateway, adapter.metric, adapter.index

    return sorted(adapters, key=priority)


def _run(args: list[str], timeout: float, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kwargs)


def powershell_command(script: str) -> list[str]:
    from base64 import b64encode
    script = "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script
    payload = b64encode(script.encode("utf-16-le")).decode("ascii")
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    exe = system / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return [str(exe), "-NoProfile", "-NonInteractive", "-EncodedCommand", payload]


def powershell(script: str, timeout: float) -> str:
    result = _run(powershell_command(script), timeout)
    if result.returncode:
        raise OSError("Windows could not complete the network check.")
    return result.stdout.strip()


WIFI_NAME = re.compile(r"wi-?fi|wireless|wlan|802\.11", re.I)
ROUTE_LINE = re.compile(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d{1,3}(?:\.\d{1,3}){3})\s+(\d{1,3}(?:\.\d{1,3}){3})\s+(\d+)\s*$")


def parse_default_routes(text: str) -> dict[str, tuple[str, int]]:
    """'route print -4 0.0.0.0' rows -> {interface IPv4: (gateway, metric)}. Numeric columns, so no locale issue."""
    routes: dict[str, tuple[str, int]] = {}
    for line in text.splitlines():
        match = ROUTE_LINE.match(line)
        if match:
            gateway, interface, metric = match.group(1), match.group(2), int(match.group(3))
            if interface not in routes or metric < routes[interface][1]:
                routes[interface] = (gateway, metric)
    return routes


def fast_rows(adapters=None, route_text: str | None = None) -> list[dict]:
    """Adapter rows without the NetAdapter/NetTCPIP cmdlets, which take 10-25 s on some PCs (seen on the TUF, Dec 13).

    ifaddr (a zeroconf dependency) lists the IPv4 interfaces; route print gives the default gateway and metric.
    """
    if adapters is None:
        import ifaddr

        adapters = ifaddr.get_adapters()
    if route_text is None:
        try:
            route_text = _run(["route.exe", "print", "-4", "0.0.0.0"], 2.0).stdout
        except (OSError, subprocess.TimeoutExpired):
            route_text = ""
    routes = parse_default_routes(route_text)
    rows = []
    for adapter in adapters:
        name = str(getattr(adapter, "nice_name", "") or getattr(adapter, "name", ""))
        for ip in getattr(adapter, "ips", []):
            if not isinstance(ip.ip, str):
                continue
            gateway, metric = routes.get(ip.ip, ("", 9999))
            rows.append({"ip": ip.ip, "prefix": int(ip.network_prefix), "index": int(getattr(adapter, "index", 0) or 0),
                         "name": name, "description": name, "gateway": gateway, "metric": metric,
                         "wifi": bool(WIFI_NAME.search(name))})
    return rows


def network() -> tuple[list[Adapter], str | None]:
    """Fast path first (ifaddr + route print, well under a second); the PowerShell cmdlets only as a fallback."""
    def wifi():
        try:
            return parse_wifi_ssid(_run(["netsh.exe", "wlan", "show", "interfaces"], 3.0).stdout)
        except (OSError, subprocess.TimeoutExpired):
            return None

    with ThreadPoolExecutor(max_workers=1) as pool:
        ssid = pool.submit(wifi)
        try:
            rows = fast_rows()
        except Exception:
            rows = []
        name = ssid.result()
    adapters = select_adapters(rows, name)
    if adapters:
        return adapters, name
    return network_powershell()


def network_powershell() -> tuple[list[Adapter], str | None]:
    script = """
    $rows = foreach ($a in Get-NetAdapter -Physical | Where-Object Status -eq Up) {
      $interface = Get-NetIPInterface -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
      if (!$interface) { continue }
      $route = Get-NetRoute -InterfaceIndex $a.ifIndex -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
               Sort-Object RouteMetric | Select-Object -First 1
      foreach ($ip in Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                         Where-Object { $_.AddressState -eq 'Preferred' -and -not $_.SkipAsSource }) {
        @{ ip=$ip.IPAddress; prefix=$ip.PrefixLength; index=$a.ifIndex; name=$a.Name;
           description=$a.InterfaceDescription; gateway=$route.NextHop;
           metric=([int]$interface.InterfaceMetric + [int]$route.RouteMetric);
           wifi=([int]$a.NdisPhysicalMedium -in 1,9) }
      }
    }
    ConvertTo-Json -InputObject @($rows) -Compress
    """
    def wifi():
        try:
            return parse_wifi_ssid(_run(["netsh.exe", "wlan", "show", "interfaces"], 3.0).stdout)
        except (OSError, subprocess.TimeoutExpired):
            return None

    with ThreadPoolExecutor(max_workers=1) as pool:
        ssid = pool.submit(wifi)
        rows = json.loads(powershell(script, 25))
        name = ssid.result()
    return select_adapters(rows or [], name), name


def manual_address(raw: str) -> str:
    value = raw.strip().lower()
    host, sep, port = value.partition(":")
    if sep and port != str(SMB):
        raise ValueError("invalid")
    host = host.removesuffix(".")
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        if (not host or len(host) > 253 or host.replace(".", "").isdigit()
                or not all(LABEL.fullmatch(label) for label in host.split("."))):
            raise ValueError("invalid") from None
        return host
    if ip.is_unspecified or ip.is_multicast or ip.is_loopback or int(ip) == 0xffffffff:
        raise ValueError("invalid")
    return str(ip)


@dataclass(frozen=True)
class Candidate:
    host: str
    name: str = "ASIAIR"
    named: bool = False
    api: bool = False


def broadcast(adapter: Adapter, timeout: float = 0.85) -> list[Candidate]:
    request_id = secrets.randbelow(2**30)
    query = json.dumps({"id": request_id, "method": "scan_air", "name": "iphone"}).encode()
    deadline = time.monotonic() + timeout
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind((str(adapter.ip.ip), 0))
        sock.sendto(query, (str(adapter.ip.network.broadcast_address), DISCOVERY))
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            try:
                packet, (host, port) = sock.recvfrom(4096)
            except TimeoutError:
                break
            except ConnectionResetError:
                # Windows can surface an ICMP unreachable from a peer on UDP.
                continue
            try:
                response = json.loads(packet)
            except (ValueError, RecursionError):
                continue
            if not isinstance(response, dict) or port != DISCOVERY or not adapter.contains(host):
                continue
            result = response.get("result")
            if (response.get("id") == request_id and response.get("method") == "scan_air"
                    and response.get("code") == 0 and isinstance(result, dict)
                    and result.get("ip") == host and isinstance(result.get("model"), str)):
                found.append(Candidate(host, str(result.get("name") or "ASIAIR")[:100], named=True))
    return found


def mdns(adapter: Adapter, hostname: str = "asiair.local", *, browse_services: bool = True) -> list[Candidate]:
    import asyncio

    from zeroconf import DNSOutgoing, DNSQuestion, ServiceStateChange, const
    from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

    async def browse() -> list[Candidate]:
        service = "_smb._tcp.local."
        found: set[str] = set()

        def advertised(zeroconf, service_type, name, state_change):
            if state_change in {ServiceStateChange.Added, ServiceStateChange.Updated} and len(found) < 64:
                found.add(name)

        async def resolve(zc, name):
            info = AsyncServiceInfo(service, name)
            await info.async_request(zc, 350)
            if info.port == SMB:
                for address in info.parsed_addresses():
                    if adapter.contains(address):
                        return Candidate(address, name.split("._smb.", 1)[0], "asiair" in name.lower())
            return None

        async with AsyncZeroconf(interfaces=[str(adapter.ip.ip)]) as azc:
            zc = azc.zeroconf
            browser = AsyncServiceBrowser(zc, service, handlers=[advertised]) if browse_services else None
            try:
                question = DNSQuestion(hostname + ".", const._TYPE_A, const._CLASS_IN)
                packet = DNSOutgoing(const._FLAGS_QR_QUERY)
                packet.add_question(question)
                zc.async_send(packet)
                await asyncio.sleep(1.5)
                record = zc.cache.get_by_details(question.name, question.type, question.class_)
                results = [hit for hit in await asyncio.gather(*(resolve(zc, name) for name in found)) if hit]
                if record and adapter.contains(address := socket.inet_ntoa(record.address)):
                    results.append(Candidate(address, hostname, named=True))
                return results
            finally:
                if browser:
                    await browser.async_cancel()

    return asyncio.run(browse())


RESOLVE_NAMES = ("asiair.local", "asiair.lan", "asiair")


def tcp_open(adapter: Adapter, host: str, port: int, timeout: float = 0.2) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout, source_address=(str(adapter.ip.ip), 0)):
            return True
    except OSError:
        return False


# A single 0.65 s check missed a real ASIAIR about half the time: Windows had the name,
# and the TCP handshake was just slower than the budget. Three tries of 1.5 s each.
TCP_TRIES = 3
TCP_TIMEOUT_S = 1.5


def tcp_probe(adapter: Adapter, host: str, port: int, *, tries: int = TCP_TRIES,
              timeout: float = TCP_TIMEOUT_S, open_fn=None) -> bool:
    opener = tcp_open if open_fn is None else open_fn
    for _ in range(max(1, tries)):
        if opener(adapter, host, port, timeout=timeout):
            return True
    return False


def sweep(adapter: Adapter) -> list[Candidate]:
    def candidate(host: str) -> Candidate | None:
        storage = tcp_open(adapter, host, SMB, timeout=0.6)
        api_ports = [tcp_open(adapter, host, port, timeout=0.12) for port in API]
        if not storage:
            return None
        names = netbios_names(host, timeout_s=0.15)
        name = next((name for name in names if "asiair" in name.lower()), "")
        return Candidate(host, name or "ASIAIR", bool(name), all(api_ports))

    hosts = [host for host in subnet_hosts(str(adapter.ip.ip)) if adapter.contains(host)]
    with ThreadPoolExecutor(max_workers=64) as pool:
        return [hit for hit in pool.map(candidate, hosts) if hit]


def locally_resolved(host: str, adapters: list[Adapter]) -> str | None:
    for row in socket.getaddrinfo(host, SMB, socket.AF_INET, socket.SOCK_STREAM):
        address = row[4][0]
        if any(a.contains(address) for a in adapters):
            return address
    return None


def _attempt(action, *args) -> list[Candidate]:
    try:
        return action(*args)
    except (OSError, RuntimeError, ImportError):
        return []


def candidates(adapter: Adapter, ssid: str | None) -> list[Candidate]:
    def gateways() -> list[Candidate]:
        hits = []
        if adapter.contains(ASIAIR_GATEWAY) and tcp_open(adapter, ASIAIR_GATEWAY, SMB):
            hits.append(Candidate(ASIAIR_GATEWAY, "ASIAIR hotspot", is_asiair_ssid(ssid)))
        if adapter.gateway and adapter.contains(adapter.gateway) and tcp_open(adapter, adapter.gateway, SMB):
            hits.append(Candidate(adapter.gateway))
        return hits

    def by_name() -> list[Candidate]:
        # Windows' own resolver (it answers asiair.local over mDNS with its own retries). On the TUF this found
        # the ASIAIR every time while the 0.7 s zeroconf query and the 0.2 s sweep missed it on some runs.
        hits = []
        for name in RESOLVE_NAMES:
            try:
                address = locally_resolved(name, [adapter])
            except OSError:
                address = None
            if address and all(hit.host != address for hit in hits):
                hits.append(Candidate(address, "ASIAIR", named=True))
        return hits

    with ThreadPoolExecutor(max_workers=5) as pool:
        probes = [pool.submit(_attempt, action, *args) for action, args in (
            (by_name, ()), (broadcast, (adapter,)), (mdns, (adapter,)), (gateways, ()), (sweep, (adapter,)),
        )]
        hits = [hit for probe in probes for hit in probe.result()]
    by_host = {}
    for hit in sorted(hits, key=lambda hit: (not hit.named, not hit.api)):
        by_host.setdefault(hit.host, hit)
    return list(by_host.values())


def verify(hit: Candidate, *, manual: bool = False) -> dict | None:
    """Verify guest storage before offering or connecting to a device."""
    from host.asiair.discovery import share_has_asiair_layout
    from host.asiair.smb_io import SmbSession

    conn = SmbSession(hit.host, SMB)
    try:
        shares = conn.matching_shares(ASIAIR_SHARES)
        if shares and (manual or hit.named or any(
            name in ASIAIR_SHARES[:2] or share_has_asiair_layout(conn.open_share(name)) for name in shares
        )):
            return {"host": hit.host, "name": hit.name}
    except Exception:
        return None
    finally:
        conn.close()
    return None


def worker(action: str, raw: str, adapters: list[Adapter], ssid: str | None) -> None:
    if action == "discover":
        adapter = adapters[0]
        for hit in candidates(adapter, ssid):
            if tcp_open(adapter, hit.host, SMB, timeout=1.5) and (device := verify(hit)):
                print(json.dumps(device), flush=True)
        return

    address = None
    if raw.endswith(".local"):
        for adapter in adapters[:2]:
            try:
                hits = mdns(adapter, raw, browse_services=False)
            except (OSError, RuntimeError, ImportError):
                continue
            if hits:
                address = hits[0].host
                break
    if not address:
        try:
            address = locally_resolved(raw, adapters)
        except OSError:
            address = None
    if not address:
        print(json.dumps({"error": "wrong_network"}), flush=True)
        return
    adapter = next((item for item in adapters if item.contains(address)), None)
    if adapter is None:
        print(json.dumps({"error": "wrong_network"}), flush=True)
        return
    if not tcp_probe(adapter, address, SMB):
        # The first answer (often mDNS) can be a stale address. Ask the Windows resolver and try again.
        try:
            alt = locally_resolved(raw, adapters)
        except OSError:
            alt = None
        alt_adapter = next((item for item in adapters if alt and item.contains(alt)), None)
        if alt_adapter is None or not tcp_probe(alt_adapter, alt, SMB):
            print(json.dumps({"error": "not_found"}), flush=True)
            return
        address, adapter = alt, alt_adapter
    device = verify(Candidate(address), manual=True)
    print(json.dumps(device or {"error": "shares"}), flush=True)


def worker_budget(action: str) -> float:
    """Seconds the probe worker may run. A real ASIAIR takes 5-11 s to finish an SMB login and share
    listing over Wi-Fi (TUF, Dec 13), so the old 6.2 s budget turned every real device into not_found.
    STARPARTY_EQUIPMENT_BUDGET_S overrides it (3-60)."""
    try:
        value = float(os.environ.get("STARPARTY_EQUIPMENT_BUDGET_S", ""))
        if 3 <= value <= 60:
            return value
    except ValueError:
        pass
    return 30.0 if action == "discover" else 20.0


_probe_lock = threading.Lock()
_probe_proc: subprocess.Popen | None = None
PROBE_INTERVAL_S = 30.0


def cancel_probe() -> bool:
    """Stop the Find or Connect worker. True when a worker was still running."""
    with _probe_lock:
        proc = _probe_proc
    if proc is None or proc.poll() is not None:
        return False
    proc.kill()
    return True


class ProbeGate:
    """Remembers the last SMB status probe so a poll cannot start another within 30 s."""

    def __init__(self) -> None:
        self.at = 0.0
        self.body: dict | None = None
        self.running = False


def puller_view(status) -> dict:
    """The fields the My Equipment screen shows. No share listing and no new SMB session."""

    def value(name, default=None):
        if isinstance(status, dict):
            return status.get(name, default)
        return getattr(status, name, default)

    retry = value("next_retry_in_s")
    state = value("state") or "idle"
    return {
        "state": state,
        "puller": state,
        "address": value("address"),
        "reconnect_attempt": int(value("reconnect_attempt") or 0),
        "next_retry_in_s": None if retry is None else float(retry),
        "frames_pulled": int(value("frames_pulled") or 0),
        "current_file": value("current_file"),
        "current_bytes": int(value("current_bytes") or 0),
        "current_total": int(value("current_total") or 0),
    }


def status_report(puller, device: dict | None, gate: ProbeGate, now: float, start_probe) -> dict:
    """Puller state for the screen.

    A connected puller never starts an SMB probe. Any other state starts one at most
    every 30 seconds, and the call itself does not wait for that probe.
    """
    view = puller_view(puller)
    if view["state"] == "connected":
        host = view["address"] or (device or {}).get("host")
        body = {**view, "name": "ASIAIR"}
        if host:
            body["host"] = host
        return body
    if not device:
        return {**view, "error": "not_found"}
    due = gate.body is None or (now - gate.at) >= PROBE_INTERVAL_S
    if due and not gate.running:
        gate.running = True
        gate.at = now
        start_probe(device["host"])
    extra = dict(gate.body or {})
    extra.update(view)
    if "host" not in extra:
        extra["host"] = device["host"]
    return extra


def request(action: str, raw: str = "") -> dict:
    global _probe_proc
    if action != "discover":
        try:
            raw = manual_address(raw)
        except ValueError:
            return {"error": "invalid"}
    try:
        adapters, ssid = network()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"error": "no_network"}
    if not adapters:
        return {"error": "no_network"}

    # smbclient has process-wide guest settings and its RPC can outlive a TCP
    # timeout. A dedicated, killable process keeps both away from the puller.
    executable = probe_executable()
    root = Path(__file__).resolve().parents[2]
    boot = "import sys; sys.path.insert(0, sys.argv.pop(1)); from host.asiair.windows_equipment import main; main()"
    payload = json.dumps([action, raw, [{"ip": str(a.ip.ip), "prefix": a.ip.network.prefixlen,
                                        "index": a.index, "gateway": a.gateway, "metric": a.metric,
                                        "wifi": a.wifi} for a in adapters], ssid])
    proc = None
    output = ""
    try:
        proc = subprocess.Popen(
            [str(executable), "-c", boot, str(root)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with _probe_lock:
            _probe_proc = proc
        try:
            output_bytes, _err = proc.communicate(input=payload.encode("utf-8"), timeout=worker_budget(action))
            output = output_bytes.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            proc.kill()
            output_bytes, _err = proc.communicate()
            output = (output_bytes or b"").decode("utf-8", "replace")
    except OSError:
        output = ""
    finally:
        with _probe_lock:
            if _probe_proc is proc:
                _probe_proc = None
    results = []
    for line in output.splitlines():
        try:
            results.append(json.loads(line))
        except ValueError:
            continue
    if action == "discover":
        return {"devices": results} if results else {"error": "not_found"}
    return results[0] if results else {"error": "not_found"}


def main() -> None:
    action, raw, rows, ssid = json.load(sys.stdin)
    worker(action, raw, select_adapters(rows, ssid), ssid)


def last_device(root: Path) -> dict | None:
    from host.asiair.locate import ipv4, normalize_mac

    try:
        device = json.loads((root / "equipment-asiair.json").read_text(encoding="utf-8"))
        host = ipv4(str(device["host"]))
        if not host:
            return None
        saved = {"host": host}
        mac = normalize_mac(device.get("mac"))
        if mac:
            saved["mac"] = mac
        return saved
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remember_device(root: Path, device: dict) -> None:
    import tempfile

    from host.asiair.locate import ipv4, normalize_mac

    host = ipv4(str(device.get("host") or ""))
    if not host:
        return
    payload = {"host": host}
    mac = normalize_mac(device.get("mac"))
    if mac:
        payload["mac"] = mac
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as output:
            pending = Path(output.name)
            json.dump(payload, output)
        os.replace(pending, root / "equipment-asiair.json")
    except OSError:
        # A read-only settings folder does not make a successful connection fail.
        pass
    finally:
        if pending:
            try:
                pending.unlink(missing_ok=True)
            except OSError:
                pass
