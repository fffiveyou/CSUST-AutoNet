"""Read-only path comparisons. None of these diagnostics grants login permission."""
from __future__ import annotations

import os
import re
import subprocess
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


def compare_proxy(probes, *, proxy=None, factory=create_direct_session) -> str:
    """Compare only targets just verified directly. Never forward a portal URL."""
    if not probes:
        return "skip"
    try:
        values = (proxy or WindowsSystemProxy()).capture().values
        if not values["ProxyEnable"].value or values["AutoConfigURL"].value:
            return "skip"
        server = str(values["ProxyServer"].value or "")
    except (OSError, RuntimeError, KeyError):
        return "skip"

    count = 0
    successes = 0
    with factory() as session:
        for probe in probes:
            scheme = probe.url.split(":", 1)[0]
            endpoint = local_proxy(server, scheme)
            if not endpoint:
                continue
            count += 1
            try:
                with session.get(probe.url, proxies={scheme: endpoint}, timeout=(1.5, 2),
                                 allow_redirects=False, stream=True) as response:
                    if response.status_code != probe.status_code:
                        continue
                    if probe.body is None or next(response.iter_content(128), b"").strip() == probe.body.encode():
                        successes += 1
            except requests.RequestException:
                continue
    if count < 2:
        return "skip"
    if successes == count:
        return "ok"
    return "partial" if successes else "failed"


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
