import math
import struct
import threading
import time
from typing import Any, Dict, List, Optional

try:
    import pyaudiowpatch as pyaudio
    PYAUDIOWPATCH_AVAILABLE = True
except ImportError:
    pyaudio = None
    PYAUDIOWPATCH_AVAILABLE = False


class AudioReactiveEngine:
    """Captures desktop audio (WASAPI loopback on Windows) or generates a realistic mock beat signal."""

    def __init__(self, mock_mode: bool = False, device_id: str = "default", enabled: bool = True):
        self._lock = threading.RLock()
        self.mock_mode = bool(mock_mode)
        self.device_id = str(device_id or "default")
        self.enabled = bool(enabled)

        self._active = False
        self._running = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._level: float = 0.0
        self._bass: float = 0.0
        self._beat: bool = False
        self._avg_energy: float = 0.05
        self._source: str = "idle"
        self._manual_override: Optional[Dict[str, Any]] = None

    def configure(self, device_id: Optional[str] = None, enabled: Optional[bool] = None) -> None:
        restart_needed = False
        with self._lock:
            if device_id is not None:
                new_id = str(device_id or "default").strip() or "default"
                if new_id != self.device_id:
                    self.device_id = new_id
                    restart_needed = self._running
            if enabled is not None:
                self.enabled = bool(enabled)
                if not self.enabled and self._running:
                    self.stop()
        if restart_needed and self.enabled:
            self.stop()
            self.start()

    def set_device(self, device_id: str) -> str:
        self.configure(device_id=device_id)
        return self.device_id

    def list_devices(self) -> List[Dict[str, str]]:
        devices: List[Dict[str, str]] = [
            {
                "id": "default",
                "name": "System Default Output (WASAPI Loopback)",
                "type": "loopback",
            }
        ]
        if self.mock_mode:
            devices.extend([
                {"id": "mock_speakers", "name": "Speakers (Realtek High Definition Audio)", "type": "mock"},
                {"id": "mock_sonar", "name": "SteelSeries Sonar - Gaming", "type": "mock"},
                {"id": "mock_headphones", "name": "Headphones (Wireless DAC)", "type": "mock"},
            ])
            return devices

        if PYAUDIOWPATCH_AVAILABLE and pyaudio is not None:
            pa = None
            try:
                pa = pyaudio.PyAudio()
                for loopback in pa.get_loopback_device_info_generator():
                    idx = str(loopback.get("index"))
                    name = str(loopback.get("name") or f"Loopback {idx}")
                    devices.append({"id": idx, "name": name, "type": "wasapi"})
            except Exception as exc:
                print(f"[AudioReactive] Device enumeration warning: {exc}")
            finally:
                if pa is not None:
                    try:
                        pa.terminate()
                    except Exception:
                        pass
        return devices

    def ensure_running(self, should_run: bool) -> None:
        if should_run and self.enabled:
            self.start()
        elif not should_run:
            self.stop()

    def start(self) -> None:
        with self._lock:
            if not self.enabled or self._running:
                return
            self._stop_event.clear()
            self._running = True
            self._active = True
            self._thread = threading.Thread(target=self._capture_loop, daemon=True, name="audio-reactive")
            self._thread.start()

    def stop(self) -> None:
        t: Optional[threading.Thread] = None
        with self._lock:
            if not self._running:
                self._active = False
                return
            self._stop_event.set()
            t = self._thread
            self._thread = None
            self._running = False
            self._active = False
            self._level = 0.0
            self._bass = 0.0
            self._beat = False
        if t is not None and t.is_alive():
            t.join(timeout=0.5)

    def inject_test_signal(self, level: float, bass: float, beat: bool = False) -> None:
        """Deterministic helper for unit tests to simulate live audio without sleep."""
        with self._lock:
            self._manual_override = {
                "level": max(0.0, min(1.0, float(level))),
                "bass": max(0.0, min(1.0, float(bass))),
                "beat": bool(beat),
                "active": True,
                "source": "test",
            }

    def clear_test_signal(self) -> None:
        with self._lock:
            self._manual_override = None

    def get_level(self) -> Dict[str, Any]:
        with self._lock:
            if self._manual_override is not None:
                return {
                    **self._manual_override,
                    "device_id": self.device_id,
                    "enabled": self.enabled,
                }
            return {
                "level": round(self._level, 3),
                "bass": round(self._bass, 3),
                "beat": bool(self._beat),
                "active": bool(self._active and self.enabled),
                "source": self._source,
                "device_id": self.device_id,
                "enabled": self.enabled,
            }

    def _capture_loop(self) -> None:
        if self.mock_mode:
            self._run_mock_loop()
            return

        if PYAUDIOWPATCH_AVAILABLE and pyaudio is not None:
            self._run_wasapi_loop()
            return

        # Graceful fallback when running on non-Windows without loopback audio
        self._source = "unavailable"
        while not self._stop_event.wait(0.25):
            with self._lock:
                self._level = 0.0
                self._bass = 0.0
                self._beat = False

    def _run_mock_loop(self) -> None:
        self._source = "mock_loopback"
        t0 = time.monotonic()
        bpm = 124.0
        beat_period = 60.0 / bpm
        while not self._stop_event.is_set():
            now = time.monotonic() - t0
            cycle = now % 12.0
            # Periodic 2.5s quiet bridge to demonstrate smooth silence fallback
            if cycle > 9.5:
                target_level = 0.015
                target_bass = 0.01
                beat = False
            else:
                phase = (now % beat_period) / beat_period
                kick = math.exp(-phase * 5.2)
                sub = 0.28 + 0.22 * math.sin(now * 2.1)
                target_bass = max(0.0, min(1.0, kick * 0.85 + sub * 0.25))
                target_level = max(0.0, min(1.0, kick * 0.68 + sub * 0.45))
                beat = phase < 0.18

            with self._lock:
                self._level = self._level * 0.45 + target_level * 0.55
                self._bass = self._bass * 0.40 + target_bass * 0.60
                self._beat = beat
            self._stop_event.wait(0.033)

    def _run_wasapi_loop(self) -> None:
        pa = None
        stream = None
        try:
            pa = pyaudio.PyAudio()
            target_info = None

            if self.device_id != "default":
                try:
                    idx = int(self.device_id)
                    info = pa.get_device_info_by_index(idx)
                    if info.get("isLoopbackDevice", False):
                        target_info = info
                except Exception:
                    target_info = None

            if target_info is None:
                wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                default_speakers = pa.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
                if not default_speakers.get("isLoopbackDevice", False):
                    for loopback in pa.get_loopback_device_info_generator():
                        if default_speakers["name"] in loopback["name"]:
                            target_info = loopback
                            break
                else:
                    target_info = default_speakers

            if target_info is None:
                self._source = "no_loopback_device"
                while not self._stop_event.wait(0.5):
                    pass
                return

            channels = max(1, int(target_info.get("maxInputChannels", 2)))
            rate = max(16000, int(target_info.get("defaultSampleRate", 48000)))
            chunk = 1024

            stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                frames_per_buffer=chunk,
                input=True,
                input_device_index=int(target_info["index"]),
            )
            self._source = "wasapi_loopback"

            low_lp = 0.0
            alpha = 0.08  # simple single-pole low-pass for bass emphasis
            while not self._stop_event.is_set():
                try:
                    raw = stream.read(chunk, exception_on_overflow=False)
                except Exception:
                    self._stop_event.wait(0.05)
                    continue

                count = len(raw) // 2
                if count <= 0:
                    continue
                samples = struct.unpack(f"<{count}h", raw)

                sum_sq = 0.0
                bass_sq = 0.0
                step = channels
                n_mono = max(1, count // step)
                for i in range(0, count, step):
                    mono = samples[i] / 32768.0
                    low_lp = low_lp + alpha * (mono - low_lp)
                    sum_sq += mono * mono
                    bass_sq += low_lp * low_lp

                rms = math.sqrt(sum_sq / n_mono)
                bass_rms = math.sqrt(bass_sq / n_mono)
                norm_level = min(1.0, rms * 3.4)
                norm_bass = min(1.0, bass_rms * 4.5)

                with self._lock:
                    self._avg_energy = self._avg_energy * 0.94 + norm_bass * 0.06
                    self._beat = norm_bass > max(0.18, self._avg_energy * 1.45)
                    self._level = self._level * 0.35 + norm_level * 0.65
                    self._bass = self._bass * 0.30 + norm_bass * 0.70

        except Exception as exc:
            self._source = f"error:{exc}"
            print(f"[AudioReactive] WASAPI capture stopped: {exc}")
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
