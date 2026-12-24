"""Build-bounded Burnout 2 Xbox six-speaker decoding.

AC-025 retail callback c58a0 starts at state zero (c5982), routes voices to
bins (4,5), (0,1), (2,3), and consumes source indices 2,1,0. The native
stream class accepts these XADPCM formats through 110571's capability-table
override; voice construction copies each route before the callback mutates it.
This is static executable evidence, not a measurement of speaker hardware.
"""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
from pathlib import Path

from ..model.audio import Waveform, interleaved

AC025_SHA256 = "b5207c40c11d7c5b5e129ef555f7632fa3584a4240bd0421c2b1b9ad9bfed7bf"
AC025_PAL_SHA256 = "d1b7788240100395645b5a064c5836c3ba602fd9537e9356025745943cdc230d"
VERIFIED_EXECUTABLES = (AC025_SHA256, AC025_PAL_SHA256)
# Xbox DirectSound bins 0..5 and WAVE mask bits 0..5 have the same roles.
# Platform definitions: Cxbx-Reloaded XbDSoundTypes.h, XDSMIXBIN_*;
# WAV: Microsoft WAVEFORMATEXTENSIBLE / Channel Mask documentation.
SPEAKERS = ("front left", "front right", "front center", "LFE", "back left", "back right")
SOURCE_CHANNELS = ((1, 0), (1, 1), (0, 0), (0, 1), (2, 0), (2, 1))
PROVENANCE = ("Six-speaker output: front left, front right, center, LFE, back left, back right. "
              "Routing verified against this AC-025 Xbox executable. "
              "The original stereo groups remain listed below.")


@dataclass(frozen=True)
class Routing:
    executable_sha256: str
    source_channels: tuple = SOURCE_CHANNELS
    channel_mask: int = 0x3F
    provenance: str = PROVENANCE


def routing(bank, executable_sha256):
    """Return the verified fresh-mode-4 route, or None for an unproven layout.

    Other channel counts, codecs, flag modes and adaptive multisegment banks
    retain their independent groups. Names and filename suffixes are irrelevant.
    """
    fmt = getattr(bank, "stream_format", None)
    if (executable_sha256 not in VERIFIED_EXECUTABLES or not bank.decodable
            or bank.codec != "XADPCM" or fmt is None or fmt.endian != "<"
            or len(fmt.substreams) != 3 or len(fmt.segments) != 1):
        return None
    for index, sub in enumerate(fmt.substreams):
        wave = sub.wave
        if (sub.index != index or wave.data_type != "XADPCM"
                or wave.bit_depth != 4 or wave.channels != 2
                or wave.sample_rate != 48000 or wave.flags != 0
                or wave.misc_size != 0):
            return None
    return Routing(executable_sha256)


#: The last letters of the three groups of one mix, in the order of
#: ``SOURCE_CHANNELS``: center and low bass, front, back.
GROUPS = ("cs", "lr", "lsrs")
NAMED = ("Six speakers from the groups %scs, %slr, and %slsrs: front left, front right, "
         "center, low bass, back left, back right. The March 2003 prototype keeps song 3 "
         "as one six-channel recording, and each of its channels is the same side of the "
         "same group.")


def named_mixes(bank):
    """`[(name of the mix, (cs, lr, lsrs))]` for groups that say what they are.

    The names carry the mapping, so no executable is needed. It was checked on
    2026-12-23 against `music/trk03mgdd.rws` of the 2003-03-28 prototype, whose
    two mixes (`trk03igddwm`, `trk03bsddwm`) are six-channel PCM: every one of
    their twelve channels correlates at 0.999 or more, at one level, with the
    group and side that ``SOURCE_CHANNELS`` gives it in the retail file, and
    with no other as well. A file of a race holds two mixes, one for the race
    (`ig`) and one for boosting (`bs`), so it has six groups.
    """
    fmt = getattr(bank, "stream_format", None)
    if (fmt is None or not bank.decodable or bank.codec != "XADPCM"
            or fmt.endian != "<" or len(fmt.segments) != 1):
        return []
    at = {}
    for index, sub in enumerate(fmt.substreams):
        wave = sub.wave
        if wave.channels == 2 and wave.sample_rate == 48000 and sub.name:
            at.setdefault(sub.name.casefold(), index)
    out = []
    for name in at:
        stem = name[:-2]
        if name.endswith("lr") and all(stem + g in at for g in GROUPS):
            out.append((stem, tuple(at[stem + g] for g in GROUPS)))
    # The race before the boost, as the game plays them.
    return sorted(out, key=lambda m: ("ig" not in m[0], m[0]))


def _lane(bank, substream, channel, frames):
    """One channel of one stereo group as pieces, gathered when it is read."""
    from ..codecs import xadpcm
    try:
        held, lanes = xadpcm.lanes(xadpcm.substream_bytes(
            bank.payload, bank.stream_format, substream, 0,
            bank.truncated), 2)
        # In a cut file the groups can end a packet apart.
        if held != frames and not (bank.truncated and held > frames):
            raise ValueError("A six-speaker group did not decode to its "
                             "declared stereo extent.")
        yield from lanes[channel]
    except (xadpcm.XAdpcmError, xadpcm.StreamFormatError, IndexError) as error:
        raise ValueError(str(error)) from error


def decode(bank, executable_sha256, *, segment=0, groups=None):
    """One verified bank as six interleaved PCM channels, with no gain changes.

    Each channel goes straight to its place, so the mix costs its own size
    and no second copy: the longest is 152 MB.
    Any unequal extent, invalid route or decode failure refuses the combination.
    `groups` are the substreams of one of `named_mixes`.
    """
    route = Routing("") if groups else routing(bank, executable_sha256)
    if route is None or segment != 0:
        raise ValueError("This bank has no verified six-speaker routing for that executable and segment.")
    groups = groups or (0, 1, 2)
    from ..codecs import rwaudio
    lasts = [rwaudio.music_frame_estimate(bank, segment=0, substream=i) for i in groups]
    frames = min(lasts)
    if frames <= 0 or max(lasts) != frames and not bank.truncated:
        raise ValueError("Six-speaker groups must have identical nonempty frame extents.")
    samples = interleaved(frames, [
        _lane(bank, groups[group], channel, frames)
        for group, channel in route.source_channels])
    return Waveform((bank.stream_name or "Music") + " / Six speakers", samples,
                    48000, 6, channel_mask=route.channel_mask)


def executable_for(source):
    """Bounded same-game companion lookup for loose music and direct disc members."""
    from ..core import locator, openable
    try:
        loc = locator.parse(str(source or ""))
        if loc.segments:
            if len(loc.segments) != 1 or loc.last.resolver != locator.DISC:
                return ""
            member = Path(loc.last.key.replace("\\", "/"))
            if member.parent.as_posix().lower() not in ("/music0", "/music1"):
                return ""
            # Resolve the boot through the shared disc resolver: XDVDFS as
            # well as ISO9660. Its index belongs to storage and is reused.
            boot = str(loc.parent.child(locator.DISC, "/default.xbe"))
        else:
            path = Path(loc.host)
            if path.parent.name.lower() not in ("music0", "music1"):
                return ""
            directory = str(path.parent.parent)
            boot = next((p for n, p in openable.directory_files(directory)
                         if n.lower() == "default.xbe"), "")
        if not boot:
            return ""
        stamp = Path(locator.parse(boot).host).stat()
        return _executable_digest(boot, stamp.st_size, stamp.st_mtime_ns)
    except (OSError, ValueError):
        return ""


@lru_cache(maxsize=12)
def _executable_digest(boot, host_size, host_mtime):
    from ..core import openable
    result = openable.read(boot, limit=16 * 1024 * 1024)
    if result.problem or result.truncated or not result.blob:
        return ""
    digest = hashlib.sha256(result.blob).hexdigest()
    return digest if digest in VERIFIED_EXECUTABLES else ""
