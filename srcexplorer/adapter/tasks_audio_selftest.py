"""EXPLORE surface. Deterministic PCM fixture for the capture-only native
playback check."""
from __future__ import annotations


def fixture():
    """Return an owned SDK waveform bank and its independent PCM16 reference."""
    import struct
    from types import SimpleNamespace
    from srcsdk.model.audio import Waveform

    samples = [((frame * 17 + channel * 2003) % 60001) - 30000
               for frame in range(4800) for channel in range(6)]
    reference = struct.pack('<%dh' % len(samples), *samples)
    wave = Waveform('Six-channel native self-test', samples, 48000, 6,
                    channel_mask=0x3f)
    asset = SimpleNamespace(audio=[SimpleNamespace(label=label, waveform=wave)
                                  for label in ('First', 'Unavailable', 'Last')])
    return asset, reference
