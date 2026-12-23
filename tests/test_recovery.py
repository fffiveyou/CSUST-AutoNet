from unittest.mock import Mock
from system.recovery import TrayHealth, supervise


def exercise(codes, times=(), shutdown=None):
    run = Mock(side_effect=codes)
    sleep = Mock()
    code = supervise(False, Mock(), run=run, now=Mock(side_effect=times),
                     sleep=sleep, shutting_down=shutdown or (lambda: False))
    return code, run, sleep


def test_no_restart_after_clean_exit_or_shutdown():
    assert exercise([0])[1].call_count == 1
    assert exercise([3], shutdown=Mock(side_effect=[False, True]))[1].call_count == 1
    assert exercise([4], [0], Mock(side_effect=[False, False, True]))[1].call_count == 1


def test_restart_in_tray_and_stop_on_repeated_crash():
    code, run, sleep = exercise([70, 5, 7], [0, 5, 12])
    assert code == 1 and run.call_count == 3
    assert "--background" not in run.call_args_list[0].args[0]
    assert "--background" in run.call_args_list[1].args[0]
    assert [c.args[0] for c in sleep.call_args_list] == [3, 6]
    assert exercise([70, 70, 70, 0], [0, 10, 600])[0] == 0


def test_tray_probe_debounces_and_rebuilds():
    tray, log = Mock(), Mock()
    probe = Mock(return_value=False)
    health = TrayHealth()
    health.check(tray, log, probe)
    tray.isSystemTrayAvailable.return_value = False
    health.check(tray, log, probe)
    tray.isSystemTrayAvailable.return_value = True
    health.check(tray, log, probe)
    tray.show.assert_not_called()
    health.check(tray, log, probe)
    tray.hide.assert_called_once()
    tray.show.assert_called_once()
    probe.return_value = True
    health.check(tray, log, probe)
    health.check(tray, log, probe)
    tray.show.assert_called_once()

    # A missing native window matters once its class has been identified.
    probe.return_value = None
    health.check(tray, log, probe)
    health.check(tray, log, probe)
    assert tray.show.call_count == 2
