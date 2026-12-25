import sys
import threading
import time
from contextlib import suppress
from importlib import import_module

from luml.experiments.backends import Backend

SAMPLE_INTERVAL = 10.0
HEARTBEAT_INTERVAL = 30.0


class SystemMetrics(threading.Thread):
    """One sampler per running experiment, without keeping the tracker alive."""

    def __init__(
        self, backend: Backend, experiment_id: str, system_metrics: bool
    ) -> None:
        super().__init__(daemon=True)
        self.backend = backend
        self.experiment_id = experiment_id
        self.system_metrics = system_metrics
        self.warned = False
        self.stopped = threading.Event()

    def stop(self) -> None:
        self.stopped.set()
        if self is not threading.current_thread():
            self.join()

    def heartbeat(self, *, initial: bool = False) -> None:
        with suppress(Exception):
            self.backend.record_heartbeat(self.experiment_id)
        if not initial and not self.warned:
            with suppress(Exception):
                status = self.backend.get_run_status(self.experiment_id)
                if status and status.per_day:
                    sys.stderr.write(
                        f"This experiment is growing by about {status.per_day} a day\n"
                    )
                    self.warned = True

    def run(self) -> None:
        if self.system_metrics:
            # psutil tracks the previous CPU reading separately for each thread.
            with suppress(Exception):
                import_module("psutil").cpu_percent()
        now = time.monotonic()
        heartbeat = now + HEARTBEAT_INTERVAL
        sample = now + SAMPLE_INTERVAL if self.system_metrics else float("inf")
        while not self.stopped.wait(min(heartbeat, sample) - time.monotonic()):
            now = time.monotonic()
            if now >= heartbeat:
                heartbeat = now + HEARTBEAT_INTERVAL
                self.heartbeat()
            if now >= sample:
                sample = now + SAMPLE_INTERVAL
                self.sample()

    def sample(self, *, initial: bool = False) -> None:
        # Missing sensors and failed writes must not interrupt training or
        # prevent the other readings from being recorded.
        # psutil is not installed in Pyodide, so it is looked up at each reading.
        with suppress(Exception):
            cpu = import_module("psutil").cpu_percent(
                interval=0.01 if initial else None
            )
            self.backend.log_dynamic(self.experiment_id, "system/cpu_utilization", cpu)
        with suppress(Exception):
            memory = import_module("psutil").virtual_memory().used / 1e9
            self.backend.log_dynamic(self.experiment_id, "system/memory_gb", memory)

        with suppress(Exception):
            nvml = import_module("pynvml")
            nvml.nvmlInit()
            try:
                count = nvml.nvmlDeviceGetCount()
                if not count:
                    return
                devices = [nvml.nvmlDeviceGetHandleByIndex(i) for i in range(count)]
                utilization = sum(
                    nvml.nvmlDeviceGetUtilizationRates(d).gpu for d in devices
                )
                used = sum(nvml.nvmlDeviceGetMemoryInfo(d).used for d in devices)
            finally:
                nvml.nvmlShutdown()
            self.backend.log_dynamic(
                self.experiment_id, "system/gpu_utilization", utilization / count
            )
            self.backend.log_dynamic(
                self.experiment_id, "system/gpu_memory_gb", used / 1e9
            )
