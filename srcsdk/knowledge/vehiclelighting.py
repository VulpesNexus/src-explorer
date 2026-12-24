"""Exact executable context providers for native vehicle lighting.

This does not select a garage for an arbitrary vehicle or substitute a stock
light rig when a track context is absent. The caller explicitly requests the
front-end pass and supplies the executable bytes whose identity is checked.
"""
import hashlib
import struct

#: Front-end coefficient words by the SHA-256 of the executable they were read
#: from. The decision is the executable's own digest, never a title: a build
#: whose words have been measured is a new row here. Measured so far: the
#: Burnout Revenge PS2 prototype of 2005-07-14 (RenderFrontEnd0x2D8A60).
_FRONTEND_WORDS_BY_EXECUTABLE = {
    'bc952dcfef242838eb1619c2f38bd61498f0c803a1f0f5d67f872fec3d7febe6': (
        0x3F200000, 0x3EFDC609, 0xBE3EBF44,
        0x3E99999A, 0x3E966666, 0xBE2E786F,
        0xBE20D5CE, 0xBE733333, 0x3E066666),
}


def frontend_coefficients(executable, *, mirrored):
    """Return nine coefficients for a verified front-end vehicle pass.

    Revenge PS2 2005-07-14 RenderFrontEnd0x2D8A60 writes these binary32
    words to essential+92..124. Its floor reflection pass flips coefficient
    indices1,3,5,7 AND the relevant object-matrix Y lanes. This function only
    supplies the coefficients; it does not transform geometry or pass a
    mirrored matrix to the proper-rotation coefficient API.

    Unknown executable identities return None. No other build is inferred.
    """
    if type(mirrored) is not bool:
        raise ValueError('Mirrored pass requires an explicit boolean')
    if not isinstance(executable, (bytes, bytearray, memoryview)):
        raise TypeError('Executable requires bytes')
    measured = _FRONTEND_WORDS_BY_EXECUTABLE.get(
        hashlib.sha256(bytes(executable)).hexdigest())
    if measured is None:
        return None
    words = tuple(word ^ (0x80000000 if mirrored and i in (1,3,5,7) else 0)
                  for i,word in enumerate(measured))
    return struct.unpack('<9f',struct.pack('<9I',*words))


from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class FrontendLighting:
    coefficients: tuple = ()
    executable: str = ''
    sha256: str = ''
    reason: str = ''

    @property
    def available(self):
        return bool(self.coefficients)


@lru_cache(maxsize=8)
def _frontend_for_boot(path,size,mtime):
    from ..core import openable
    result=openable.read(path,limit=128*1024*1024)
    if result.problem or result.truncated:
        return FrontendLighting(executable=path,reason=str(result.problem or 'Boot executable exceeds the bounded read limit.'))
    digest=hashlib.sha256(result.blob).hexdigest()
    coefficients=frontend_coefficients(result.blob,mirrored=False)
    if coefficients is None:
        return FrontendLighting(executable=path,sha256=digest,
            reason='Native front-end vehicle lighting is not verified for this executable.')
    return FrontendLighting(coefficients=coefficients,executable=path,sha256=digest,
        reason='Verified Revenge PS2 2005-07-14 front-end coefficients; track lighting and automatic pass selection remain separate.')


def frontend_for_asset(path):
    '''Discover this asset's boot context and offer the verified front-end rig.

    This offers a named phase; it does not silently select it for an arbitrary
    track/vehicle. Exact boot bytes are checked and unknown builds are refused.
    Local builds and disc members use core.title.boot_locator, never a global
    corpus search or a sibling executable from another loaded game.
    '''
    from ..core import title,locator
    import os
    try:
        boot=title.boot_locator(path)
        if not boot:
            return FrontendLighting(reason='No uniquely identified owning game boot executable is available.')
        stat=os.stat(locator.parse(boot).host)
        return _frontend_for_boot(boot,stat.st_size,stat.st_mtime_ns)
    except (OSError,ValueError,KeyError) as exc:
        return FrontendLighting(reason='Native front-end context unavailable: '+str(exc))
