from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from app.incidents import Incidents
from network.detector import PUBLIC_PROBES
from network.diagnostics import compare_proxy, intel_error_in_events, local_proxy
from network.models import DetectionResult as Result, NetworkStatus as Status
from system.wifi import WifiConnectResult, WifiConnectState
from test_phase6 import complete_portal_url, make_controller


@pytest.mark.parametrize("endpoint", ["server.test:7890", "x@127.0.0.1:7890",
                                      "127.0.0.1:70000", "127.0.0.1:0", "localhost:80/path"])
def test_never_probe_external_or_ambiguous_proxy(endpoint):
    assert local_proxy(endpoint, "https") is None


def test_protocol_specific_loopback():
    server = "http=127.0.0.1:7890;https=localhost:7891"
    assert local_proxy(server, "https") == "http://127.0.0.1:7891"
    assert local_proxy("http=localhost:7890", "https") is None


@pytest.mark.parametrize("outcomes, expected", [
    ([204, 204], "ok"), ([204, 302], "partial"),
    ([requests.Timeout(), 500], "failed"), ([302, 302], "failed")])
def test_compare_only_directly_verified_targets(outcomes, expected):
    proxy = Mock()
    values = {k: SimpleNamespace(value=v) for k, v in
              dict(ProxyEnable=1, AutoConfigURL=None, ProxyServer="127.0.0.1:7890").items()}
    proxy.capture.return_value = SimpleNamespace(values=values)
    get = Mock(side_effect=[nullcontext(SimpleNamespace(status_code=n)) if isinstance(n, int)
                            else n for n in outcomes])
    factory = lambda: nullcontext(SimpleNamespace(get=get))
    assert compare_proxy(PUBLIC_PROBES[1:], proxy=proxy, factory=factory) == expected
    assert get.call_count == 2
    for call, probe in zip(get.call_args_list, PUBLIC_PROBES[1:]):
        assert call.args == (probe.url,)
        assert call.kwargs["allow_redirects"] is False
        assert call.kwargs["proxies"] == {"https": "http://127.0.0.1:7890"}
    values["AutoConfigURL"].value = "pac"
    assert compare_proxy(PUBLIC_PROBES, proxy=proxy, factory=factory) == "skip"
    assert get.call_count == 2


def test_recent_intel_evidence_is_not_any_system_error():
    xml = b'<Events><Event xmlns="urn:x"><System><Provider Name="Netwtw10"/></System></Event></Events>'
    assert intel_error_in_events(xml)
    assert not intel_error_in_events(xml.replace(b"Netwtw10", b"AnotherDriver"))


def test_single_outage_and_proxy_counters():
    stats, log = Incidents(), Mock()
    def see(status, now, proxy="skip", cause=""):
        stats.observe(Result(status, 0, "message", proxy_status=proxy, cause=cause), now, log)
    see(Status.SUSPECTED_OFFLINE, 1)
    see(Status.CONNECTED, 4)
    assert stats.count == 0
    see(Status.SUSPECTED_OFFLINE, 10)
    see(Status.AUTH_REQUIRED, 13)
    see(Status.AUTH_REQUIRED, 19)
    see(Status.CONNECTED, 20, "failed")
    assert stats.count == 1 and "10.0" in stats.last and stats.proxy_count == 0
    see(Status.CONNECTED, 23, "failed")
    see(Status.CONNECTED, 30, "failed")
    see(Status.CONNECTED, 32, "ok")
    assert stats.proxy_count == 1 and "12.0" in stats.last
    see(Status.NETWORK_UNAVAILABLE, 35, cause="other_wifi")
    assert stats.started is None and stats.count == 1


def test_partial_proxy_does_not_confirm_or_end_outage():
    stats, log = Incidents(), Mock()
    def see(now, proxy):
        stats.observe(Result(Status.CONNECTED, 0, "ok", proxy_status=proxy), now, log)
    see(1, "failed")
    see(4, "partial")
    see(10, "failed")
    assert stats.proxy_count == 0
    see(13, "failed")
    see(21, "partial")
    assert stats.proxy_down and stats.proxy_started == 10
    see(24, "failed")
    see(30, "ok")
    assert stats.proxy_count == 1 and "20.0" in stats.last and not stats.proxy_down


def test_wifi_failure_never_submits_and_clears_gate(tmp_path):
    ctrl, keyring, _, created, _ = make_controller(tmp_path)
    ctrl.wifi_connector = Mock()
    ctrl.wifi_connector.ensure_connected.return_value = WifiConnectResult(WifiConnectState.FAILED, "wifi")
    ctrl.wifi_event = lambda: True
    ctrl.network_detector.consecutive_public_failures = 2
    ctrl.network_detector._portal_candidate = complete_portal_url()
    result = ctrl.check_network()
    assert result.cause == "adapter_event"
    assert ctrl.network_detector.consecutive_public_failures == 0
    assert ctrl.network_detector._portal_candidate is None
    ctrl.process_detection(result)
    ctrl.request_authentication(automatic=True)
    assert keyring.reads == 0 and not created


def test_auto_fuse_and_restart_from_zero(tmp_path):
    ctrl, keys, _, created, _ = make_controller(tmp_path)
    ctrl.process_detection(Result(Status.AUTH_REQUIRED, 2, "login", complete_portal_url()))
    ctrl.network_detector.consecutive_public_failures = 2
    ctrl.state_machine.automatic_authentication_paused = True
    ctrl.request_authentication(automatic=True)
    assert keys.reads == 0
    ctrl.state_machine.automatic_authentication_paused = False
    ctrl.request_authentication(automatic=True)
    ctrl.request_authentication(automatic=True)
    assert len(created) == 1 and keys.reads == 1
    assert ctrl.network_detector.consecutive_public_failures == 0
    log = ctrl.current_log_path().read_text(encoding="utf-8")
    assert "Automatic authentication state: CONNECTED" in log
    assert "Manual authentication" not in log
    assert not any(v in log for v in ("saved-password", "wlanusermac", "student"))


def test_offscreen_quick_check_and_single_auto_login(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ui.main_window import MainWindow
    import time
    app = QApplication.instance() or QApplication([])
    ctrl, _, proxy, created, _ = make_controller(tmp_path)
    ctrl.config.update(monitor_interval=360, auto_auth=True)
    window = MainWindow(ctrl)
    calls = []
    def detect():
        calls.append(time.monotonic())
        if len(calls) == 1:
            return Result(Status.SUSPECTED_OFFLINE, 1, "first")
        return Result(Status.AUTH_REQUIRED, 2, "login", complete_portal_url(), cause="portal")
    ctrl.check_network = detect
    window._monitor_timer.start()
    try:
        assert window.interval_spin.value() == 360 and window._monitor_timer.interval() == 60000
        window._scheduled_detect()
        for _ in range(700):
            QTest.qWait(10)
            if created and not window._authentication_running:
                break
        assert len(calls) == 2 and 2.7 <= calls[1] - calls[0] < 4.5
        assert len(created) == 1 and proxy.prepared == proxy.restored == 1
        assert window.incidents.count == 1 and window.incidents.started is None
        assert "断网 1 次" in window.stats_label.text()
        assert window._monitor_timer.interval() == 60000
        assert not window._quick_timer.isActive()
        for _ in range(2):
            window._network_check_completed(Result(Status.CONNECTED, 0, "ok", proxy_status="failed"))
        assert "代理路径异常" in window.status_label.text()
        assert window.incidents.proxy_count == 1 and len(created) == 1
        window._network_check_completed(Result(Status.NETWORK_UNAVAILABLE, 0, "other", cause="other_wifi"))
        assert window._monitor_timer.interval() == 360000
        window._network_check_completed(Result(Status.SUSPECTED_OFFLINE, 1, "first"))
        assert window._quick_timer.isActive()
    finally:
        window.minimize_check.setChecked(False)
        window.close()
        app.processEvents()
    assert not window._quick_timer.isActive()


def test_proxy_only_failure_and_unknown_network_stay_read_only(tmp_path):
    ctrl, keyring, _, created, _ = make_controller(tmp_path)
    ctrl.wifi_connector = Mock()
    ctrl.wifi_connector.ensure_connected.return_value = WifiConnectResult(
        WifiConnectState.ALREADY_CONNECTED, "ready")
    ctrl.network_detector = Mock(passed_probes=list(PUBLIC_PROBES[:2]))
    ctrl.network_detector.check.side_effect = [
        Result(Status.CONNECTED, 0, "ok"), Result(Status.NETWORK_UNAVAILABLE, 2, "unknown")]
    ctrl.proxy_probe = Mock(return_value="failed")
    ctrl.wifi_event = lambda: False
    result = ctrl.check_network()
    assert result.status is Status.CONNECTED and result.proxy_status == "failed"
    ctrl.process_detection(result)
    ctrl.request_authentication(automatic=True)
    second = ctrl.check_network()
    assert second.cause == "unconfirmed" and second.proxy_status == "skip"
    ctrl.process_detection(second)
    ctrl.request_authentication(automatic=True)
    assert ctrl.proxy_probe.call_count == 1 and keyring.reads == 0 and not created


def test_manual_source_and_private_logs(tmp_path):
    ctrl, _, _, _, _ = make_controller(tmp_path)
    ctrl.process_detection(Result(Status.AUTH_REQUIRED, 2, "login", complete_portal_url()))
    ctrl.request_authentication()
    log = ctrl.current_log_path().read_text(encoding="utf-8")
    assert "Manual authentication state: CONNECTED" in log
    assert "Automatic authentication" not in log
    assert "saved-password" not in log and "wlanuser" not in log
