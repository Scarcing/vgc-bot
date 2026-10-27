from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import shutil
import subprocess
import threading
import time

import psutil

GIB = 1024 ** 3


class WindowsJob:
    """Hard aggregate CPU and committed-memory limits inherited by child processes."""

    def __init__(self, memory_gib: float, cpu_percent: int):
        if os.name != 'nt':
            raise RuntimeError('This resource profile requires Windows Job Objects')
        class Basic(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                        ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                        ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD),
                        ('SchedulingClass', wintypes.DWORD)]
        class Io(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                'ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
                'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]
        class Extended(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', Basic), ('IoInfo', Io),
                        ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                        ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]
        class Cpu(ctypes.Structure):
            _fields_ = [('ControlFlags', wintypes.DWORD), ('CpuRate', wintypes.DWORD)]
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.GetCurrentProcess.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = Extended()
        limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x200  # kill children on close; job memory
        limits.JobMemoryLimit = int(memory_gib * GIB)
        cpu = Cpu(1 | 4, int(cpu_percent * 100))  # enable + hard cap, 1/100 percent units
        for kind, value in [(9, limits), (15, cpu)]:
            if not self.kernel.SetInformationJobObject(self.handle, kind, ctypes.byref(value), ctypes.sizeof(value)):
                raise ctypes.WinError(ctypes.get_last_error())
        if not self.kernel.AssignProcessToJobObject(self.handle, self.kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
        observed_limits, observed_cpu = Extended(), Cpu()
        for kind, value in [(9, observed_limits), (15, observed_cpu)]:
            if not self.kernel.QueryInformationJobObject(self.handle, kind, ctypes.byref(value), ctypes.sizeof(value), None):
                raise ctypes.WinError(ctypes.get_last_error())
        if observed_limits.JobMemoryLimit != limits.JobMemoryLimit or observed_cpu.CpuRate != cpu.CpuRate:
            raise RuntimeError('Windows did not retain the requested job limits')
        self.verified = {'job_memory_gib': observed_limits.JobMemoryLimit / GIB,
                         'cpu_hard_cap_percent': observed_cpu.CpuRate / 100,
                         'queried_from_windows': True}
        self.extended_type = Extended
        # Keep this handle alive until process exit: closing it would terminate this job.

    def close(self):
        """After children are closed, permit orderly parent exit without self-kill."""
        if not self.handle:
            return
        limits = self.extended_type()
        if not self.kernel.QueryInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits), None):
            raise ctypes.WinError(ctypes.get_last_error())
        limits.BasicLimitInformation.LimitFlags &= ~0x2000
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.kernel.CloseHandle(self.handle)
        self.handle = None


class ResourceMonitor:
    def __init__(self, config: dict, root):
        self.config, self.root = config, root
        self.process = psutil.Process()
        self.stop_event = threading.Event()
        self.reason = None
        self.latest = {}
        self.error = None
        self.thermal_paused = False

    def gpu_reasons(self, temperature, power, limit):
        """Hysteresis prevents repeated work/cooldown oscillation at the threshold."""
        cfg = self.config
        reasons = []
        if 'gpu_pause_temperature_c' in cfg:
            if temperature >= cfg['gpu_pause_temperature_c']:
                self.thermal_paused = True
            elif temperature <= cfg['gpu_resume_temperature_c']:
                self.thermal_paused = False
            if self.thermal_paused:
                reasons.append('GPU cooling: temperature threshold')
        if 'gpu_power_limit_w' in cfg:
            # Verify the driver cap, rather than treating software duty pacing as watts.
            if limit > cfg['gpu_power_limit_w'] + 1:
                reasons.append('GPU driver power cap missing or changed')
        return reasons

    def sample(self):
        mem = psutil.virtual_memory()
        processes = [self.process, *self.process.children(recursive=True)]
        rss = sum(p.memory_info().rss for p in processes if p.is_running()) / GIB
        result = subprocess.run(['nvidia-smi', '--query-gpu=memory.free,memory.used,utilization.gpu,temperature.gpu,power.draw,power.limit',
                                 '--format=csv,noheader,nounits', '--id=0'], capture_output=True,
                                text=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or 'GPU monitoring failed')
        free, used, util, temperature, power, power_limit = [float(x.strip()) for x in result.stdout.strip().split(',')]
        self.latest = {'available_ram_gib': round(mem.available / GIB, 2),
                       'process_tree_rss_gib': round(rss, 2),
                       'system_cpu_percent': psutil.cpu_percent(),
                       'gpu_free_gib': round(free / 1024, 2),
                       'gpu_used_gib': round(used / 1024, 2), 'gpu_utilization_percent': util,
                       'gpu_temperature_c': temperature, 'gpu_power_w': power,
                       'gpu_driver_power_limit_w': power_limit,
                       'disk_free_gib': round(shutil.disk_usage(self.root).free / GIB, 1),
                       'sampled_at': time.time()}
        reasons = self.gpu_reasons(temperature, power, power_limit)
        if mem.available / GIB < self.config['min_system_available_gib']: reasons.append('system RAM reserve')
        if free / 1024 < self.config['min_gpu_free_gib']: reasons.append('GPU free-memory reserve')
        if shutil.disk_usage(self.root).free / GIB < self.config['min_disk_free_gib']: reasons.append('disk reserve')
        if rss > self.config['job_memory_gib'] * 0.9: reasons.append('pipeline RAM near hard limit')
        self.reason = ', '.join(reasons) if reasons else None
        self.error = None

    def _run(self):
        while not self.stop_event.wait(self.config['poll_seconds']):
            try:
                self.sample()
            except Exception as exc:
                self.error = str(exc)
                self.reason = 'resource monitor unavailable: ' + str(exc)

    def start(self):
        self.sample()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if hasattr(self, 'thread'):
            self.thread.join(timeout=10)


class DutyCycle:
    """GPU work/rest pacing; not a hard GPU-utilization or power limit."""
    def __init__(self, fraction):
        self.fraction = fraction

    def finish(self, started):
        import torch
        torch.cuda.synchronize()
        rest = (time.monotonic() - started) * (1 / self.fraction - 1)
        time.sleep(rest)


def apply_limits(config):
    if not 1 <= config['cpu_hard_cap_percent'] <= 90: raise ValueError('CPU cap must be 1–90%')
    if not 0 < config['cpu_affinity_fraction'] <= 0.9: raise ValueError('CPU affinity must leave spare CPUs')
    if not 0 < config['gpu_work_duty_fraction'] <= 0.9: raise ValueError('GPU duty must leave rest time')
    if config['min_system_available_gib'] < 4 or config['min_gpu_free_gib'] < 2:
        raise ValueError('Resource reserves must leave at least 4 GiB RAM and 2 GiB VRAM')
    if 'gpu_pause_temperature_c' in config:
        if not 40 <= config['gpu_resume_temperature_c'] < config['gpu_pause_temperature_c'] <= 82:
            raise ValueError('GPU cooling thresholds require resume < pause <= 82 C')
    if config['job_memory_gib'] > psutil.virtual_memory().total / GIB - config['min_system_available_gib']:
        raise ValueError('Pipeline RAM limit would consume the system reserve')
    proc = psutil.Process()
    job = WindowsJob(config['job_memory_gib'], config['cpu_hard_cap_percent'])
    proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    allowed = proc.cpu_affinity()
    proc.cpu_affinity(allowed[:max(1, int(len(allowed) * config['cpu_affinity_fraction']))])
    job.verified['logical_cpu_affinity_count'] = len(proc.cpu_affinity())
    job.verified['process_priority'] = 'below_normal'
    return job
