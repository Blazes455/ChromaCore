import math
import os
import platform
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from app.backend.paths import find_lhm_dll

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    psutil = None
    PSUTIL_AVAILABLE = False


def _detect_cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            )
            name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            winreg.CloseKey(key)
            if name and str(name).strip():
                return str(name).strip()
        except Exception:
            pass
    if os.path.isfile("/proc/cpuinfo"):
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.lower().startswith("model name") and ":" in line:
                        return line.split(":", 1)[1].strip()
        except Exception:
            pass
    proc = platform.processor().strip()
    if proc and proc.lower() not in ("x86_64", "amd64", "arm64"):
        return proc
    return f"{platform.machine() or 'System'} CPU"


class _LinuxProcMetrics:
    """Lightweight /proc fallback for CPU/RAM metrics when psutil is not installed."""

    def __init__(self):
        self._prev_per_cpu: Optional[List[tuple[int, int]]] = None

    def _read_cpu_times(self) -> List[tuple[int, int]]:
        times: List[tuple[int, int]] = []
        try:
            with open("/proc/stat", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("cpu") and len(line) > 3 and line[3].isdigit():
                        parts = [int(x) for x in line.split()[1:]]
                        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
                        total = sum(parts)
                        times.append((idle, total))
        except Exception:
            pass
        return times

    def cpu_loads(self) -> tuple[float, List[float]]:
        curr = self._read_cpu_times()
        if not curr:
            return 0.0, [0.0] * (os.cpu_count() or 1)
        if self._prev_per_cpu is None or len(self._prev_per_cpu) != len(curr):
            self._prev_per_cpu = curr
            return 0.0, [0.0] * len(curr)

        per_core: List[float] = []
        for (idle_a, total_a), (idle_b, total_b) in zip(self._prev_per_cpu, curr):
            dt = total_b - total_a
            di = idle_b - idle_a
            if dt <= 0:
                per_core.append(0.0)
            else:
                per_core.append(round(max(0.0, min(100.0, (1.0 - di / dt) * 100.0)), 1))
        self._prev_per_cpu = curr
        total_pct = round(sum(per_core) / max(1, len(per_core)), 1)
        return total_pct, per_core

    def memory_info(self) -> Dict[str, float]:
        mem_total_kb = 0
        mem_avail_kb = 0
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        mem_total_kb = int(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        mem_avail_kb = int(line.split()[1])
        except Exception:
            pass
        if mem_total_kb <= 0:
            return {"total_gb": 0.0, "used_gb": 0.0, "available_gb": 0.0, "percent": 0.0}
        used_kb = max(0, mem_total_kb - mem_avail_kb)
        total_gb = round(mem_total_kb / (1024 * 1024), 1)
        used_gb = round(used_kb / (1024 * 1024), 1)
        avail_gb = round(mem_avail_kb / (1024 * 1024), 1)
        pct = round((used_kb / mem_total_kb) * 100.0, 1)
        return {"total_gb": total_gb, "used_gb": used_gb, "available_gb": avail_gb, "percent": pct}


class HardwareMonitor:
    """Dynamic system telemetry reader via LibreHardwareMonitor + psutil (or safe fallbacks)."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None, mock_mode: bool = False):
        self._lock = threading.RLock()
        self._cfg: Dict[str, Any] = dict(cfg or {})
        self.mock_mode = bool(mock_mode)
        self._start_time = time.monotonic()

        self._lhm_available = False
        self._computer = None
        self._loaded_dll_path: Optional[str] = None
        self._cpu_fallback_name = _detect_cpu_name()
        self._proc_fallback = _LinuxProcMetrics()

        self.history: Dict[str, List[Any]] = {
            "gpu_temp": [],
            "gpu_hotspot": [],
            "cpu_load": [],
            "gpu_fan": [],
        }
        self.max_history = 30
        self._last_stats: Dict[str, Any] = {}
        self._last_poll_time: float = 0.0
        self._manual_temp_override: Optional[float] = None

        self._init_lhm()

    def update_config(self, cfg: Dict[str, Any]) -> None:
        with self._lock:
            old_dll = self._cfg.get("lhm_dll_path")
            old_enabled = self._cfg.get("enabled", True)
            self._cfg = dict(cfg or {})
            if old_dll != self._cfg.get("lhm_dll_path") or old_enabled != self._cfg.get("enabled", True):
                self.close()
                self._init_lhm()
            self._last_poll_time = 0.0

    def _init_lhm(self) -> None:
        if self.mock_mode or not self._cfg.get("enabled", True):
            self._lhm_available = False
            self._computer = None
            return

        dll_path = find_lhm_dll(str(self._cfg.get("lhm_dll_path") or ""))
        if not dll_path:
            self._lhm_available = False
            return

        try:
            import clr
            clr.AddReference(dll_path)
            from LibreHardwareMonitor.Hardware import Computer
            comp = Computer()
            comp.IsCpuEnabled = True
            comp.IsGpuEnabled = True
            comp.IsMotherboardEnabled = True
            comp.IsMemoryEnabled = True
            comp.IsControllerEnabled = True
            comp.Open()
            self._computer = comp
            self._lhm_available = True
            self._loaded_dll_path = dll_path
            print(f"[HardwareMonitor] Loaded LibreHardwareMonitorLib from {dll_path}")
        except Exception as exc:
            self._lhm_available = False
            self._computer = None
            print(f"[HardwareMonitor] LHM unavailable ({exc}); using OS telemetry fallback.")

    def set_mock_temperature(self, temp: Optional[float]) -> None:
        """Testing helper to inject an exact primary temperature."""
        with self._lock:
            self._manual_temp_override = float(temp) if temp is not None else None
            self._last_poll_time = 0.0

    def _apply_label_overrides(self, stats: Dict[str, Any]) -> None:
        labels = self._cfg.get("hardware_labels") or {}
        if labels.get("cpu_name"):
            stats["cpu"]["name"] = str(labels["cpu_name"])
        if labels.get("gpu_name"):
            stats["gpu"]["name"] = str(labels["gpu_name"])
        if labels.get("motherboard_name"):
            stats["motherboard"]["name"] = str(labels["motherboard_name"])
        if labels.get("cooler_name"):
            stats["cooler"]["name"] = str(labels["cooler_name"])

    def get_stats(self, force: bool = False) -> Dict[str, Any]:
        with self._lock:
            poll_sec = max(0.1, float(self._cfg.get("poll_interval_ms", 500)) / 1000.0)
            now = time.time()
            if not force and self._last_stats and (now - self._last_poll_time < poll_sec):
                return self._last_stats.copy()

            self._last_poll_time = now

            if self.mock_mode:
                stats = self._build_mock_stats(now)
            else:
                stats = self._build_live_stats(now)

            self._apply_label_overrides(stats)

            # Calculate VRAM percent
            total_vram = stats["gpu"].get("vram_total_mb") or 0
            used_vram = stats["gpu"].get("vram_used_mb") or 0
            if total_vram > 0:
                stats["gpu"]["vram_percent"] = round((used_vram / total_vram) * 100.0, 1)
            else:
                stats["gpu"]["vram_percent"] = 0.0

            if self._manual_temp_override is not None:
                stats["gpu"]["temp_core"] = round(self._manual_temp_override, 1)
                stats["primary_temp"] = round(self._manual_temp_override, 1)
            else:
                stats["primary_temp"] = (
                    stats["gpu"].get("temp_core")
                    or stats["gpu"].get("temp_hotspot")
                    or stats["cpu"].get("temp")
                    or 45.0
                )

            if stats["gpu"].get("temp_core") is not None:
                self.history["gpu_temp"].append(stats["gpu"]["temp_core"])
            if stats["gpu"].get("temp_hotspot") is not None:
                self.history["gpu_hotspot"].append(stats["gpu"]["temp_hotspot"])
            self.history["cpu_load"].append(stats["cpu"]["load"])
            self.history["gpu_fan"].append(stats["gpu"].get("fan_rpm") or 0)

            for k in self.history:
                if len(self.history[k]) > self.max_history:
                    self.history[k].pop(0)

            stats["history"] = {k: list(v) for k, v in self.history.items()}
            self._last_stats = stats
            return stats.copy()

    def _build_mock_stats(self, now: float) -> Dict[str, Any]:
        t = time.monotonic() - self._start_time
        gpu_temp = round(54.0 + 13.0 * math.sin(t * 0.45), 1)
        hotspot = round(gpu_temp + 8.4 + 2.0 * math.cos(t * 0.7), 1)
        mem_temp = round(gpu_temp + 4.2, 1)
        cpu_temp = round(48.0 + 9.0 * math.sin(t * 0.35 + 1.0), 1)
        core_loads = [round(max(4.0, min(98.0, 28.0 + 24.0 * math.sin(t * 1.1 + i * 0.45))), 1) for i in range(16)]
        cpu_load = round(sum(core_loads) / len(core_loads), 1)
        gpu_fan_pct = round(max(0.0, min(100.0, (gpu_temp - 35.0) * 1.8)), 1)
        gpu_fan_rpm = int(gpu_fan_pct * 24) if gpu_temp > 42.0 else 0
        power_w = round(55.0 + max(0.0, (gpu_temp - 40.0) * 6.5), 1)

        return {
            "timestamp": now,
            "telemetry_source": "mock",
            "lhm_available": False,
            "cpu": {
                "name": "Simulated 8-Core / 16-Thread CPU",
                "load": cpu_load,
                "core_loads": core_loads,
                "threads": 16,
                "cores": 8,
                "temp": cpu_temp,
            },
            "ram": {
                "total_gb": 32.0,
                "used_gb": round(12.4 + 0.8 * math.sin(t * 0.2), 1),
                "available_gb": round(19.6 - 0.8 * math.sin(t * 0.2), 1),
                "percent": round(38.8 + 2.5 * math.sin(t * 0.2), 1),
            },
            "gpu": {
                "name": "Simulated Radeon / GeForce GPU",
                "temp_core": gpu_temp,
                "temp_hotspot": hotspot,
                "temp_memory": mem_temp,
                "fan_rpm": gpu_fan_rpm,
                "fan_percent": gpu_fan_pct,
                "clock_core": int(1650 + 600 * (0.5 + 0.5 * math.sin(t * 0.5))),
                "clock_mem": 2250,
                "power_watts": power_w,
                "voltage": 1.045,
                "vram_used_mb": 3420,
                "vram_total_mb": 16384,
                "load_core": round(max(5.0, min(99.0, 42.0 + 35.0 * math.sin(t * 0.45))), 1),
            },
            "motherboard": {
                "name": "Simulated ATX Motherboard",
                "fans": [
                    {"name": "CPU Fan", "rpm": int(1080 + 180 * math.sin(t * 0.4))},
                    {"name": "AIO Pump", "rpm": 2380},
                    {"name": "Chassis Front", "rpm": int(920 + 120 * math.cos(t * 0.3))},
                ],
            },
            "cooler": {
                "name": "AIO Liquid Cooler (Simulated)",
                "fan_count": 3,
                "status": "Active",
            },
        }

    def _build_live_stats(self, now: float) -> Dict[str, Any]:
        if not self._cfg.get("enabled", True):
            return {
                "timestamp": now,
                "telemetry_source": "disabled",
                "lhm_available": False,
                "cpu": {"name": self._cpu_fallback_name, "load": 0.0, "core_loads": [], "threads": os.cpu_count() or 1, "cores": os.cpu_count() or 1, "temp": None},
                "ram": {"total_gb": 0.0, "used_gb": 0.0, "available_gb": 0.0, "percent": 0.0},
                "gpu": {"name": "Telemetry Disabled", "temp_core": None, "temp_hotspot": None, "temp_memory": None, "fan_rpm": 0, "fan_percent": 0, "clock_core": 0, "clock_mem": 0, "power_watts": 0, "voltage": 0, "vram_used_mb": 0, "vram_total_mb": 0, "load_core": 0},
                "motherboard": {"name": "Motherboard", "fans": []},
                "cooler": {"name": "System Cooling", "fan_count": 0, "status": "Telemetry Disabled"},
            }

        if PSUTIL_AVAILABLE and psutil is not None:
            cpu_load = round(psutil.cpu_percent(interval=None), 1)
            core_loads = [round(x, 1) for x in psutil.cpu_percent(percpu=True, interval=None)]
            threads = psutil.cpu_count(logical=True) or len(core_loads)
            cores = psutil.cpu_count(logical=False) or threads
            vm = psutil.virtual_memory()
            ram_info = {
                "total_gb": round(vm.total / (1024**3), 1),
                "used_gb": round(vm.used / (1024**3), 1),
                "available_gb": round(vm.available / (1024**3), 1),
                "percent": round(vm.percent, 1),
            }
        else:
            cpu_load, core_loads = self._proc_fallback.cpu_loads()
            threads = len(core_loads)
            cores = max(1, threads // 2)
            ram_info = self._proc_fallback.memory_info()

        stats: Dict[str, Any] = {
            "timestamp": now,
            "telemetry_source": "lhm" if self._lhm_available else ("psutil" if PSUTIL_AVAILABLE else "proc"),
            "lhm_available": self._lhm_available,
            "cpu": {
                "name": self._cpu_fallback_name,
                "load": cpu_load,
                "core_loads": core_loads,
                "threads": threads,
                "cores": cores,
                "temp": None,
            },
            "ram": ram_info,
            "gpu": {
                "name": "No Dedicated GPU Sensors Detected",
                "temp_core": None,
                "temp_hotspot": None,
                "temp_memory": None,
                "fan_rpm": 0,
                "fan_percent": 0,
                "clock_core": 0,
                "clock_mem": 0,
                "power_watts": 0,
                "voltage": 0,
                "vram_used_mb": 0,
                "vram_total_mb": 0,
                "load_core": 0,
            },
            "motherboard": {
                "name": "Detected System Board",
                "fans": [],
            },
            "cooler": {
                "name": "System Cooling",
                "fan_count": 0,
                "status": "Monitoring OS Sensors",
            },
        }

        if self._lhm_available and self._computer is not None:
            detected_coolers: List[str] = []
            try:
                for hardware in self._computer.Hardware:
                    try:
                        hardware.Update()
                    except Exception:
                        pass
                    h_type = str(hardware.HardwareType)

                    if "Gpu" in h_type:
                        stats["gpu"]["name"] = str(hardware.Name)
                        for sensor in hardware.Sensors:
                            val = sensor.Value
                            if val is None:
                                continue
                            val = float(val)
                            s_name = str(sensor.Name)
                            s_type = str(sensor.SensorType)

                            if s_type == "Temperature":
                                if "Core" in s_name or "GPU Temperature" in s_name:
                                    stats["gpu"]["temp_core"] = round(val, 1)
                                elif "Hot Spot" in s_name:
                                    stats["gpu"]["temp_hotspot"] = round(val, 1)
                                elif "Memory" in s_name:
                                    stats["gpu"]["temp_memory"] = round(val, 1)
                            elif s_type == "Fan":
                                stats["gpu"]["fan_rpm"] = int(val)
                            elif s_type == "Control" and "Fan" in s_name:
                                stats["gpu"]["fan_percent"] = round(val, 1)
                            elif s_type == "Clock":
                                if "Core" in s_name:
                                    stats["gpu"]["clock_core"] = int(val)
                                elif "Memory" in s_name:
                                    stats["gpu"]["clock_mem"] = int(val)
                            elif s_type == "Power" and ("Package" in s_name or "GPU" in s_name):
                                stats["gpu"]["power_watts"] = round(val, 1)
                            elif s_type == "Voltage" and "Core" in s_name:
                                stats["gpu"]["voltage"] = round(val, 3)
                            elif s_type == "SmallData":
                                if "Memory Used" in s_name and "D3D" not in s_name:
                                    stats["gpu"]["vram_used_mb"] = int(val)
                                elif "Memory Total" in s_name and "D3D" not in s_name:
                                    stats["gpu"]["vram_total_mb"] = int(val)
                            elif s_type == "Load" and s_name == "GPU Core":
                                stats["gpu"]["load_core"] = round(val, 1)

                    elif "Cpu" in h_type:
                        if str(hardware.Name).strip():
                            stats["cpu"]["name"] = str(hardware.Name).strip()
                        for sensor in hardware.Sensors:
                            if str(sensor.SensorType) == "Temperature" and sensor.Value is not None:
                                s_name = str(sensor.Name)
                                if "Package" in s_name or "Average" in s_name or "Core Max" in s_name or stats["cpu"]["temp"] is None:
                                    stats["cpu"]["temp"] = round(float(sensor.Value), 1)

                    elif "Motherboard" in h_type:
                        if str(hardware.Name).strip():
                            stats["motherboard"]["name"] = str(hardware.Name).strip()
                        for sub in hardware.SubHardware:
                            try:
                                sub.Update()
                            except Exception:
                                pass
                            for sensor in sub.Sensors:
                                if str(sensor.SensorType) == "Fan" and sensor.Value is not None:
                                    rpm = int(sensor.Value)
                                    if rpm > 0:
                                        stats["motherboard"]["fans"].append({
                                            "name": str(sensor.Name),
                                            "rpm": rpm,
                                        })

                    elif "Cooler" in h_type or "Controller" in h_type:
                        detected_coolers.append(str(hardware.Name).strip())
                        for sensor in hardware.Sensors:
                            if str(sensor.SensorType) == "Fan" and sensor.Value is not None:
                                rpm = int(sensor.Value)
                                if rpm > 0:
                                    stats["motherboard"]["fans"].append({
                                        "name": str(sensor.Name),
                                        "rpm": rpm,
                                    })
            except Exception:
                pass

            fan_count = len(stats["motherboard"]["fans"])
            if detected_coolers:
                stats["cooler"]["name"] = detected_coolers[0]
                stats["cooler"]["status"] = "Active"
            elif fan_count:
                stats["cooler"]["name"] = stats["motherboard"]["name"]
                stats["cooler"]["status"] = "LHM Active"
            stats["cooler"]["fan_count"] = fan_count

        return stats

    def get_thermal_temp(self, sensor_source: str = "auto") -> float:
        stats = self.get_stats()
        src = str(sensor_source or "auto").lower()
        gpu = stats.get("gpu") or {}
        cpu = stats.get("cpu") or {}
        if src == "gpu_core":
            return float(gpu.get("temp_core") or stats.get("primary_temp") or 45.0)
        if src == "gpu_hotspot":
            return float(gpu.get("temp_hotspot") or gpu.get("temp_core") or stats.get("primary_temp") or 45.0)
        if src == "cpu_package":
            return float(cpu.get("temp") or stats.get("primary_temp") or 45.0)
        return float(stats.get("primary_temp") or 45.0)

    def close(self) -> None:
        with self._lock:
            if self._computer is not None:
                try:
                    self._computer.Close()
                except Exception:
                    pass
                self._computer = None
                self._lhm_available = False
