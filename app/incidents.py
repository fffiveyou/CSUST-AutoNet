"""One incident per continuous outage, measured from the first failed observation."""
from dataclasses import dataclass
from network.models import DetectionResult, NetworkStatus


@dataclass
class Incidents:
    count: int = 0
    proxy_count: int = 0
    proxy_attempts: int = 0
    proxy_successes: int = 0
    proxy_max_ms: int | None = None
    started: float | None = None
    proxy_started: float | None = None
    cause: str = ""
    proxy_down: bool = False
    last: str = "暂无恢复记录"

    @property
    def summary(self):
        text = f"本次运行  断网 {self.count} 次   代理异常 {self.proxy_count} 次   {self.last}"
        if self.proxy_attempts:
            rate = self.proxy_successes / self.proxy_attempts
            text += f"\n代理探测成功 {self.proxy_successes}/{self.proxy_attempts}（{rate:.1%}）"
            if self.proxy_max_ms is not None:
                text += f"   本轮最慢成功响应 {self.proxy_max_ms} ms"
        return text

    def recover(self, now, logger, source):
        if self.cause and self.started is not None:
            seconds = max(0, now - self.started)
            self.last = f"上次恢复 {seconds:.1f} 秒"
            logger.info("Outage recovered count=%d cause=%s duration_s=%.1f via=%s",
                        self.count, self.cause, seconds, source)
        self.started = None
        self.cause = ""

    def observe(self, result: DetectionResult, now, logger):
        self.proxy_max_ms = None
        if result.status is NetworkStatus.CONNECTED:
            if result.proxy_status != "skip":
                self.proxy_attempts += result.proxy_attempts
                self.proxy_successes += result.proxy_successes
                self.proxy_max_ms = result.proxy_max_ms
            self.recover(now, logger, "direct")
            if result.proxy_status == "failed":
                if self.proxy_started is None:
                    self.proxy_started = now
                elif not self.proxy_down:
                    self.proxy_down = True
                    self.proxy_count += 1
                    logger.warning("Proxy path unavailable count=%d direct=ok", self.proxy_count)
            elif result.proxy_status == "partial" and self.proxy_down:
                # A confirmed outage is still open until both probes pass.
                return
            else:
                if self.proxy_down and self.proxy_started is not None:
                    if result.proxy_status in ("ok", "slow"):
                        seconds = max(0, now - self.proxy_started)
                        self.last = f"上次代理恢复 {seconds:.1f} 秒"
                        logger.info("Proxy path recovered duration_s=%.1f", seconds)
                    else:
                        logger.info("Proxy comparison stopped: no supported proxy")
                self.proxy_started = None
                self.proxy_down = False
            return
        if self.proxy_down:
            logger.info("Proxy comparison interrupted by direct connectivity loss")
        self.proxy_down = False
        self.proxy_started = None
        if result.cause == "other_wifi":
            if self.started is not None:
                logger.info("Campus observation stopped: other network")
            self.started, self.cause = None, ""
            return
        if self.started is None:
            self.started = now
        if result.status is NetworkStatus.SUSPECTED_OFFLINE:
            return
        cause = result.cause or ("portal" if result.status is NetworkStatus.AUTH_REQUIRED else "unconfirmed")
        if not self.cause:
            self.count += 1
        if self.cause != cause:
            self.cause = cause
            logger.warning("Outage count=%d cause=%s", self.count, cause)
