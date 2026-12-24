"""
srcsdk.core.mediafoundation — Windows' own audio decoder, in process.

    if mediafoundation.available():
        got = mediafoundation.decode(asf_bytes)        # -> ffmpeg.Decoded

**Why it exists: FFmpeg's `wmav2` drops music from the Burnout 2 Xbox
`.wma`.** On those 60 files FFmpeg reports a bitstream error in a few
superframes and skips six or seven 2,048-sample frames after each one
(`01.wma`: 12,288 + 14,336 + 14,336 frames). Windows' WMA decoder, reached
through Media Foundation, plays the stretches FFmpeg skips, and agrees with
FFmpeg within 1 on every sample of the Revenge `.wma` and on 97 % of the
frames both play in `01.wma` (measured 2026-10-23;
`srcsdk.tests.test_decoders`). The
decision (2026-10-23): on Windows, Media Foundation decodes WMA; FFmpeg
stays the decoder for everything else and the fallback for WMA.
`core.decoders` is the one place that makes that choice.

How it decodes
--------------
Bytes in memory become an `IStream` (`SHCreateMemStream`), then an
`IMFByteStream` (`MFCreateMFByteStreamOnStream`), then a Source Reader
(`MFCreateSourceReaderFromByteStream`) asked for 16-bit PCM on the chosen
audio stream, every other stream deselected. Samples are read until the
end-of-stream flag. No file is written and no path is passed, so the
workspace's non-ASCII folder names never matter; no process starts, so no
window can appear. Everything is `ctypes` against DLLs Windows ships
(`mfplat`, `mfreadwrite`, `shlwapi`, `ole32`): nothing is bundled.

**The whole-input check.** A decode that stopped early would hand back a
short sound that looks whole, which is the defect this module exists to
avoid. Media Foundation does not say how much of the input it parsed, so
the check is made on what it read: after the last sample the memory stream's
read position must have reached `required_bytes` (the end of the ASF Data
Object, which the caller knows; the whole input by default), and the
reader must have reported end of stream without an error. Otherwise
`MediaFoundationError` is raised and the caller falls back.

Refusals are exceptions with a sentence (`MediaFoundationUnavailable`,
`MediaFoundationError`); nothing here is fatal to the caller.

Drills (2026-10-23, `tools/drill.py`): recorded in `srcsdk.tests.test_decoders`.

Stdlib-only.
"""
import ctypes
import sys
import threading
import uuid

from . import decodecontrol
from .counts import counted

#: Name recorded on a decode this module produced.
NAME = "Windows Media Foundation"

FIRST_AUDIO = 0xFFFFFFFD
ALL_STREAMS = 0xFFFFFFFE
ENDOFSTREAM = 0x2
MF_VERSION = 0x00020070
RPC_E_CHANGED_MODE = 0x80010106
MF_E_INVALIDSTREAMNUMBER = 0xC00D36B3


class MediaFoundationUnavailable(Exception):
    """Media Foundation cannot be used here. `str()` says why."""


class MediaFoundationError(Exception):
    """Media Foundation ran and refused or stopped short. `partial` is the
    `Decoded` of what it gave until then, as `FFmpegError.partial` is."""

    partial = None


def _guid(text):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


MF_MT_MAJOR_TYPE = _guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
MF_MT_SUBTYPE = _guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
MFMediaType_Audio = _guid("73647561-0000-0010-8000-00aa00389b71")
MFAudioFormat_PCM = _guid("00000001-0000-0010-8000-00aa00389b71")
MF_MT_AUDIO_NUM_CHANNELS = _guid("37e48bf5-645e-4c5b-89de-ada9e29b696a")
MF_MT_AUDIO_SAMPLES_PER_SECOND = _guid("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
MF_MT_AUDIO_BITS_PER_SAMPLE = _guid("f2deb57f-40fa-4764-aa33-ed4f2d1ff669")

_LIBS = {}
_LOCK = threading.Lock()
_STARTED = []


def _load():
    """The four DLLs, or raise `MediaFoundationUnavailable`."""
    if not sys.platform.startswith("win"):
        raise MediaFoundationUnavailable(
            "Media Foundation is Windows' decoder and this is not Windows")
    if not _LIBS:
        try:
            _LIBS.update(ole32=ctypes.WinDLL("ole32"),
                         mfplat=ctypes.WinDLL("mfplat"),
                         mfrw=ctypes.WinDLL("mfreadwrite"),
                         shlwapi=ctypes.WinDLL("shlwapi"))
            _LIBS["shlwapi"].SHCreateMemStream.restype = ctypes.c_void_p
            _LIBS["shlwapi"].SHCreateMemStream.argtypes = (ctypes.c_char_p,
                                                           ctypes.c_uint32)
        except OSError as exc:
            raise MediaFoundationUnavailable(
                "Media Foundation is not installed on this Windows (%s); "
                "Windows N editions need the Media Feature Pack" % exc)
    return _LIBS


def _vcall(obj, index, restype, argtypes, *args):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
                       ).contents
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
    return fn(obj, *args)


def _release(obj):
    if obj and obj.value:
        _vcall(obj, 2, ctypes.c_ulong, ())


def _failure(hr, what):
    return MediaFoundationError("Media Foundation: %s failed (0x%08X)"
                                % (what, hr & 0xFFFFFFFF))


def _check(hr, what):
    if hr < 0:
        raise _failure(hr, what)


def _start():
    libs = _load()
    hr = libs["ole32"].CoInitializeEx(None, 0)          # multithreaded
    if hr < 0 and (hr & 0xFFFFFFFF) != RPC_E_CHANGED_MODE:
        raise MediaFoundationUnavailable("COM could not start (0x%08X)"
                                         % (hr & 0xFFFFFFFF))
    with _LOCK:
        if not _STARTED:
            hr = libs["mfplat"].MFStartup(ctypes.c_uint32(MF_VERSION),
                                          ctypes.c_uint32(0))
            if hr < 0:
                raise MediaFoundationUnavailable(
                    "Media Foundation would not start (0x%08X)"
                    % (hr & 0xFFFFFFFF))
            _STARTED.append(True)
    return libs


def available():
    """Can this machine use Media Foundation at all? Cheap after the first
    call; it says nothing about a particular codec."""
    try:
        _start()
        return True
    except (MediaFoundationUnavailable, OSError):
        return False


def refusal():
    try:
        _start()
        return ""
    except (MediaFoundationUnavailable, OSError) as exc:
        return str(exc)


def _audio_streams(reader):
    """Source Reader stream indices whose native type is audio, in order."""
    VP = ctypes.c_void_p
    out = []
    for index in range(64):
        mt = VP()
        hr = _vcall(reader, 5, ctypes.c_long, (ctypes.c_uint32,
                                               ctypes.c_uint32, VP),
                    index, 0, ctypes.addressof(mt))
        if hr < 0:
            if (hr & 0xFFFFFFFF) == MF_E_INVALIDSTREAMNUMBER:
                break
            continue
        major = (ctypes.c_ubyte * 16)()
        _vcall(mt, 10, ctypes.c_long, (VP, VP),
               ctypes.addressof(MF_MT_MAJOR_TYPE), ctypes.addressof(major))
        _release(mt)
        if bytes(major) == bytes(MFMediaType_Audio):
            out.append(index)
    return out


def decode(data, stream=0, required_bytes=None):
    """Decode audio stream `stream` (0 = the first audio stream) of `data` to
    16-bit PCM. Returns `core.ffmpeg.Decoded` with `log` naming this decoder.

    Raises `MediaFoundationUnavailable` or `MediaFoundationError`.
    """
    from .ffmpeg import Decoded
    libs = _start()
    VP = ctypes.c_void_p
    U32 = ctypes.c_uint32
    HR = ctypes.c_long
    data = bytes(data)
    need = len(data) if required_bytes is None else int(required_bytes)
    istream = VP(libs["shlwapi"].SHCreateMemStream(
        ctypes.c_char_p(data), U32(len(data))))
    if not istream.value:
        raise MediaFoundationError("Media Foundation: no memory stream for "
                                   "%d bytes" % len(data))
    bstream, reader, mt, cur = VP(), VP(), VP(), VP()
    try:
        _check(libs["mfplat"].MFCreateMFByteStreamOnStream(
            istream, ctypes.byref(bstream)), "MFCreateMFByteStreamOnStream")
        _check(libs["mfrw"].MFCreateSourceReaderFromByteStream(
            bstream, VP(None), ctypes.byref(reader)),
            "MFCreateSourceReaderFromByteStream")
        audio = _audio_streams(reader)
        if stream >= len(audio):
            raise MediaFoundationError(
                "Media Foundation finds %s; stream %d was "
                "asked for" % (counted(len(audio), "audio stream"), stream))
        index = audio[stream]
        _vcall(reader, 4, HR, (U32, ctypes.c_int), ALL_STREAMS, 0)
        _check(_vcall(reader, 4, HR, (U32, ctypes.c_int), index, 1),
               "SetStreamSelection")
        _check(libs["mfplat"].MFCreateMediaType(ctypes.byref(mt)),
               "MFCreateMediaType")
        _check(_vcall(mt, 24, HR, (VP, VP), ctypes.addressof(MF_MT_MAJOR_TYPE),
                      ctypes.addressof(MFMediaType_Audio)), "major type")
        _check(_vcall(mt, 24, HR, (VP, VP), ctypes.addressof(MF_MT_SUBTYPE),
                      ctypes.addressof(MFAudioFormat_PCM)), "subtype")
        _check(_vcall(mt, 21, HR, (VP, U32),
                      ctypes.addressof(MF_MT_AUDIO_BITS_PER_SAMPLE), 16),
               "bits per sample")
        _check(_vcall(reader, 7, HR, (U32, VP, VP), index, None, mt),
               "SetCurrentMediaType (no decoder for this stream?)")
        _check(_vcall(reader, 6, HR, (U32, VP), index,
                      ctypes.addressof(cur)), "GetCurrentMediaType")
        vals = []
        for key in (MF_MT_AUDIO_NUM_CHANNELS, MF_MT_AUDIO_SAMPLES_PER_SECOND,
                    MF_MT_AUDIO_BITS_PER_SAMPLE):
            v = U32()
            _check(_vcall(cur, 7, HR, (VP, VP), ctypes.addressof(key),
                          ctypes.addressof(v)), "read the output format")
            vals.append(v.value)
        channels, rate, bits = vals
        if bits != 16:
            raise MediaFoundationError("Media Foundation gives %d-bit "
                                       "samples; 16 were asked for" % bits)
        parts, failed = [], None
        ended = False
        while True:
            decodecontrol.poll()        # raises when nobody waits any more
            got_index, flags = U32(), U32()
            ts, sample = ctypes.c_longlong(), VP()
            hr = _vcall(reader, 9, HR, (U32, U32, VP, VP, VP, VP), index, 0,
                        ctypes.addressof(got_index), ctypes.addressof(flags),
                        ctypes.addressof(ts), ctypes.addressof(sample))
            if hr < 0 and parts:
                failed = _failure(hr, "ReadSample")
                break
            _check(hr, "ReadSample")
            if sample.value:
                buf = VP()
                try:
                    _check(_vcall(sample, 41, HR, (VP,), ctypes.addressof(buf)),
                           "ConvertToContiguousBuffer")
                    p, mx, ln = VP(), U32(), U32()
                    _check(_vcall(buf, 3, HR, (VP, VP, VP), ctypes.addressof(p),
                                  ctypes.addressof(mx), ctypes.addressof(ln)),
                           "Lock")
                    parts.append(ctypes.string_at(p.value, ln.value))
                    _vcall(buf, 4, HR, ())
                finally:
                    _release(buf)
                    _release(sample)
            if flags.value & ENDOFSTREAM:
                ended = True
                break
        # How far did the reader read? IStream::Seek(0, STREAM_SEEK_CUR).
        pos = ctypes.c_ulonglong()
        _vcall(istream, 5, HR, (ctypes.c_longlong, U32, VP), 0, 1,
               ctypes.addressof(pos))
        if failed is None and (not ended or pos.value < need):
            failed = MediaFoundationError(
                "Media Foundation stopped after reading %d of the %d bytes "
                "it had to, so the decode is incomplete" % (pos.value, need))
    finally:
        _release(cur)
        _release(mt)
        _release(reader)
        _release(bstream)
        _release(istream)
    pcm = b"".join(parts)
    unit = 2 * max(1, channels)
    pcm = pcm[:len(pcm) // unit * unit]
    got = Decoded(pcm, channels, rate, "decoded by %s; read %d of %d bytes"
                  % (NAME, pos.value, len(data)), (NAME,))
    if failed is not None:
        failed.partial = got
        raise failed
    return got
