"""ITU-T G.711 mu-law <-> PCM16LE conversion and synthetic tone generation."""

import math
import struct

import numpy as np

_MULAW_BIAS = 0x84
_MULAW_CLIP = 32635


def _build_mulaw_decode_table() -> np.ndarray:
    table = np.empty(256, dtype=np.int16)
    for i in range(256):
        mu_val = (~i) & 0xFF
        sign = mu_val & 0x80
        exponent = (mu_val >> 4) & 0x07
        mantissa = mu_val & 0x0F
        sample = ((mantissa << 3) + _MULAW_BIAS) << exponent
        sample -= _MULAW_BIAS
        table[i] = -sample if sign else sample
    return table


_MULAW_DECODE_TABLE = _build_mulaw_decode_table()


def _encode_mulaw_sample(sample_in: int) -> int:
    sample = int(sample_in)
    sign = 0x80 if sample < 0 else 0
    if sign:
        sample = -sample
    if sample > _MULAW_CLIP:
        sample = _MULAW_CLIP
    sample += _MULAW_BIAS

    exponent = 7
    mask = 0x4000
    while (sample & mask) == 0 and exponent > 0:
        mask >>= 1
        exponent -= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


_MULAW_ENCODE_LUT = np.array(
    [_encode_mulaw_sample(s) for s in range(-32768, 32768)], dtype=np.uint8
)


class PythonAudioCodec:
    """Fast vectorized numpy G.711 mu-law <-> PCM16LE codec behind AudioCodecProtocol."""

    def mulaw_to_pcm16(self, mulaw: bytes) -> bytes:
        if not mulaw:
            return b""
        idx = np.frombuffer(mulaw, dtype=np.uint8)
        pcm = _MULAW_DECODE_TABLE[idx]
        return pcm.astype("<i2", copy=False).tobytes()

    def pcm16_to_mulaw(self, pcm16: bytes) -> bytes:
        if len(pcm16) < 2:
            return b""
        usable = len(pcm16) - (len(pcm16) % 2)
        samples = np.frombuffer(pcm16[:usable], dtype="<i2").astype(np.int32)
        return _MULAW_ENCODE_LUT[samples + 32768].tobytes()


_DEFAULT_CODEC = PythonAudioCodec()


def mulaw_to_pcm16(mulaw: bytes) -> bytes:
    return _DEFAULT_CODEC.mulaw_to_pcm16(mulaw)


def pcm16_to_mulaw(pcm16: bytes) -> bytes:
    return _DEFAULT_CODEC.pcm16_to_mulaw(pcm16)


def generate_mulaw_tone(
    duration_ms: int = 200, freq_hz: float = 440.0, amplitude: int = 2400
) -> bytes:
    """Generate deterministic 8 kHz mu-law audio chunks for mock TTS and DTMF testing."""
    num_samples = max(1, int(8000 * duration_ms / 1000))
    pcm = bytearray(num_samples * 2)
    for n in range(num_samples):
        val = int(amplitude * math.sin(2.0 * math.pi * freq_hz * n / 8000.0))
        struct.pack_into("<h", pcm, n * 2, val)
    return pcm16_to_mulaw(bytes(pcm))
