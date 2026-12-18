"""Rolling-RMS adaptive noise filter and 120 Hz RC wind high-pass filter."""

import math

import numpy as np
from kora_voice_engine.hotpath.mulaw import mulaw_to_pcm16, pcm16_to_mulaw

ADAPTIVE_NOISE_FILTER_FLAG = "adaptive-noise-filter"
WIND_NOISE_FILTER_FLAG = "wind-noise-filter"


class RollingNoiseFilter:
    """Port of audio-noise-filter.ts implementing NoiseFilterProtocol."""

    def __init__(
        self,
        *,
        gate_multiplier: float = 2.0,
        attenuation_factor: float = 0.12,
        attack_alpha: float = 0.2,
        initial_floor: float = 40.0,
        min_floor: float = 5.0,
        max_floor: float = 2000.0,
    ) -> None:
        self._gate_multiplier = gate_multiplier
        self._attenuation_factor = attenuation_factor
        self._attack_alpha = attack_alpha
        self._noise_floor = initial_floor
        self._min_floor = min_floor
        self._max_floor = max_floor

    @property
    def noise_floor(self) -> float:
        return self._noise_floor

    def apply_pcm16(self, pcm16: bytes) -> bytes:
        if len(pcm16) < 2:
            return pcm16
        samples = np.frombuffer(pcm16, dtype="<i2").astype(np.float64)
        rms = float(np.sqrt(np.mean(samples * samples)))
        is_noise = rms < self._noise_floor * self._gate_multiplier
        if is_noise:
            updated = self._noise_floor + self._attack_alpha * (rms - self._noise_floor)
            self._noise_floor = min(self._max_floor, max(self._min_floor, updated))
            attenuated = (
                np.rint(samples * self._attenuation_factor).clip(-32768, 32767).astype("<i2")
            )
            return bytes(attenuated.tobytes())
        return pcm16

    def apply_mulaw(self, mulaw: bytes) -> bytes:
        if not mulaw:
            return mulaw
        return pcm16_to_mulaw(self.apply_pcm16(mulaw_to_pcm16(mulaw)))


class WindHighPassFilter:
    """Single-pole RC high-pass filter (120 Hz cutoff at 8 kHz) implementing HighPassProtocol."""

    def __init__(self, cutoff_hz: float = 120.0, sample_rate_hz: int = 8000) -> None:
        rc = 1.0 / (2.0 * math.pi * cutoff_hz)
        dt = 1.0 / float(sample_rate_hz)
        self._alpha = rc / (rc + dt)
        self._prev_input = 0.0
        self._prev_output = 0.0

    def apply_pcm16(self, pcm16: bytes) -> bytes:
        if len(pcm16) < 2:
            return pcm16
        samples = np.frombuffer(pcm16, dtype="<i2")
        out = np.empty_like(samples)
        alpha = self._alpha
        prev_in = self._prev_input
        prev_out = self._prev_output
        for i in range(len(samples)):
            x = float(samples[i])
            y = alpha * (prev_out + x - prev_in)
            out[i] = max(-32768, min(32767, round(y)))
            prev_in = x
            prev_out = y
        self._prev_input = prev_in
        self._prev_output = prev_out
        return bytes(out.astype("<i2", copy=False).tobytes())

    def apply_mulaw(self, mulaw: bytes) -> bytes:
        if not mulaw:
            return mulaw
        return pcm16_to_mulaw(self.apply_pcm16(mulaw_to_pcm16(mulaw)))

