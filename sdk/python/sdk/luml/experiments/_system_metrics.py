import threading
from contextlib import suppress
from importlib import import_module

import psutil

from luml.experiments.backends import Backend

SAMPLE_INTERVAL = 10.0


class SystemMetrics(threading.Thread):
    """One sampler per running experiment, without keeping the tracker alive."""

    def __init__(self, backend: Backend, experiment_id: str) -> None:
        super().__init__(daemon=True)
        self.backend = backend
        self.experiment_id = experiment_id
        self.stopped = threading.Event()

    def stop(self) -> None:
        self.stopped.set()
        if self is not threading.current_thread():
            self.join()

    def run(self) -> None:
        # psutil tracks the previous CPU reading separately for each thread.
        with suppress(Exception):
            psutil.cpu_percent()
        while not self.stopped.wait(SAMPLE_INTERVAL):
            self.sample()

    def sample(self, *, initial: bool = False) -> None:
        # Missing sensors and failed writes must not interrupt training or
        # prevent the other readings from being recorded.
        with suppress(Exception):
            cpu = psutil.cpu_percent(interval=0.01 if initial else None)
            self.backend.log_dynamic(self.experiment_id, "system/cpu_utilization", cpu)
        with suppress(Exception):
            memory = psutil.virtual_memory().used / 1e9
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
