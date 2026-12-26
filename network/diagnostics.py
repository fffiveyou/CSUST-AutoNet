"""Read-only path comparisons. None of these diagnostics grants login permission."""
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from xml.etree import ElementTree

import requests

from network.detector import create_direct_session
from system.proxy_settings import WindowsSystemProxy

_LOCAL = re.compile(r"(?:http://)?(?:localhost|127\.0\.0\.1|\[::1\]):([0-9]{1,5})", re.I)


def local_proxy(server: str, scheme: str) -> str | None:
    """Only explicit loopback HTTP proxies. Do not evaluate PAC or read secrets."""
    if "=" in server:
        values = {}
        for token in server.split(";"):
            key, _, value = token.partition("=")
            values[key.strip().lower()] = value.strip()
        server = values.get(scheme, "")
    match = _LOCAL.fullmatch(server.strip())
    if not match or not 0 < int(match[1]) <= 65535:
        return None
    host = "[::1]" if "[::1]" in server else "127.0.0.1"
    return f"http://{host}:{match[1]}"


@dataclass(frozen=True)
class ProxyCheck:
    attempts: int = 0
    successes: int = 0
    max_ms: int | None = None

    @property
    def status(self) -> str:
        if self.attempts < 2:
            return "skip"
        if self.successes != self.attempts:
            return "partial" if self.successes else "failed"
        return "slow" if (self.max_ms or 0) >= 2000 else "ok"


def _body_matches(response, expected: str | None) -> bool:
    if expected is None:
        return True
    # Small fixed test string. A short first HTTP chunk is not the whole body.
    body = bytearray()
    for part in response.iter_content(128):
        body.extend(part)
        if len(body) > 128:
            return False
    return body.strip() == expected.encode()


def measure_proxy(probes, *, proxy=None, factory=create_direct_session, clock=time.monotonic) -> ProxyCheck:
    """Measure only recently verified public probes. No credentials or portal URLs."""
    if not probes:
        return ProxyCheck()
    try:
        values = (proxy or WindowsSystemProxy()).capture().values
        if not values["ProxyEnable"].value or values["AutoConfigURL"].value:
            return ProxyCheck()
        server = str(values["ProxyServer"].value or "")
    except (OSError, RuntimeError, KeyError):
        return ProxyCheck()

    targets = []
    for probe in probes:
        scheme = probe.url.split(":", 1)[0]
        endpoint = local_proxy(server, scheme)
        if endpoint:
            targets.append((probe, {scheme: endpoint}))
    if len(targets) < 2:
        return ProxyCheck()

    times = []
    with factory() as session:
        for probe, proxies in targets:
            start = clock()
            try:
                with session.get(probe.url, proxies=proxies, timeout=(1.5, 5),
                                 allow_redirects=False, stream=True) as response:
                    if response.status_code == probe.status_code and _body_matches(response, probe.body):
                        times.append(round((clock() - start) * 1000))
            except requests.RequestException:
                continue
    return ProxyCheck(len(targets), len(times), max(times, default=None))


def compare_proxy(probes, *, proxy=None, factory=create_direct_session) -> str:
    """Status-only interface for callers that do not need measurements."""
    return measure_proxy(probes, proxy=proxy, factory=factory).status


def intel_error_in_events(xml: bytes) -> bool:
    events = ElementTree.fromstring(xml.decode("utf-8-sig", "replace"))
    return any(p.get("Name", "").lower().startswith("netwtw")
               for p in events.iterfind(".//{*}Provider"))


def recent_wifi_error(*, run=subprocess.run) -> bool:
    """Correlate Intel WLAN events without collecting names, addresses or payloads."""
    if os.name != "nt":
        return False
    query = "*[System[(EventID=5002 or EventID=5005) and TimeCreated[timediff(@SystemTime)<=180000]]]"
    try:
        utility = os.path.join(os.environ["SystemRoot"], "System32", "wevtutil.exe")
        result = run([utility, "qe", "System", "/q:" + query, "/rd:true",
                      "/c:10", "/f:xml", "/e:Events"], timeout=2, capture_output=True,
                     creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode or not result.stdout.strip():
            return False
        return intel_error_in_events(result.stdout)
    except (KeyError, OSError, subprocess.SubprocessError, ElementTree.ParseError):
        return False
