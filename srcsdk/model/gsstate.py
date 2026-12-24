"""
The PlayStation 2 Graphics Synthesizer's per-material render state.

**One owner for a fact two generations state the same way.** `ALPHA_1` and
`TEST_1` are hardware registers, so their bit layout is neither a Burnout 2 fact
nor a Burnout 3 fact — it is the console's. Generation 1 serializes them as
`PSSMaterial.mlAlpha1` / `mlTest1` (+0 and +8, Criterion's own names in the
Aug 5 DWARF) and Generation 2/3 as `CB4TrackMaterial.muTest1` (+32); the
registers behind both are identical, and before this module the vocabulary was
stated once in `model/gen2track.py` and about to be stated a second time in
`codecs/pss.py`. **A fact stated twice is a fact that will diverge.**

What lives here is the *decode* and the *semantics*. What does not is any
measurement: a corpus distribution belongs beside the generation it was
measured on, because the two differ and the difference is real evidence.

**The opacity test is derived, not tabulated, and that is the whole reason this
module exists rather than a shared constant.** `gen2track` carried
`OPAQUE_ALPHA = ((0x64, 128), (0x00, 0))` — two encodings measured over 6,974
Generation 2/3 materials and covering 95.46% of them. Measured over **22,262
Generation 1 retail PS2 materials** the population is different: `(0x64, 128)`
is 87.44%, **`(0x00, 0)` does not occur at all**, and `(0xA8, 128)` does — a
third encoding that also reduces to the source color and that the table would
have called a blend. A table of encodings is a fact about a corpus; the blend
equation is a fact about the hardware, and only the second transfers.

Nothing here reads a file, so both a codec and a model layer may use it.
"""

#: `ATST` — the GS alpha-test comparison, in the register's own bit order.
ALPHA_TESTS = ("NEVER", "ALWAYS", "LESS", "LEQUAL", "EQUAL", "GEQUAL",
               "GREATER", "NOTEQUAL")

#: `ZTST` — the GS depth-test comparison. Two bits, four values.
DEPTH_TESTS = ("NEVER", "ALWAYS", "GEQUAL", "GREATER")

#: `AFAIL` — what a failed alpha test still writes.
ALPHA_FAILS = ("KEEP", "FB_ONLY", "ZB_ONLY", "RGB_ONLY")

#: The comparisons that make an alpha test a **cut-out** rather than a switch.
#: `ALWAYS` and `NEVER` are not tests. Measured over 24,622 Generation 2/3 and
#: 22,262 Generation 1 PS2 retail materials, `ATST` takes exactly three values
#: on both — `ALWAYS`, `GREATER`, `GEQUAL` — so `NOTEQUAL` is carried for
#: completeness and has never been observed.
CUTOUT_TESTS = ("GEQUAL", "GREATER", "NOTEQUAL")

#: The `A`/`B`/`D` operand encodings in `ALPHA_1`.
CS, CD, ZERO = 0, 1, 2
#: The `C` operand encodings. `2` selects the fixed value in `FIX`.
AS, AD, FIX = 0, 1, 2

#: `FIX` at unity. GS alpha is 0..128, so 128 is 1.0 and not 255.
FIX_UNITY = 128


def alpha_test(test1):
    """`(enabled, comparison, reference)` from `TEST_1` bits 0-11."""
    return (bool(test1 & 1), ALPHA_TESTS[(test1 >> 1) & 7],
            (test1 >> 4) & 0xFF)


def alpha_fail(test1):
    """`AFAIL` — bits 12-13. What a failed alpha test still writes."""
    return ALPHA_FAILS[(test1 >> 12) & 3]


def depth_test(test1):
    """`(enabled, comparison)` from `TEST_1` bits 16-18."""
    return (bool((test1 >> 16) & 1), DEPTH_TESTS[(test1 >> 17) & 3])


def blend(alpha1):
    """`(A, B, C, D, FIX)` — the operands of `(A - B) * C + D`.

    Returned as the register's own encodings rather than names, because naming
    an operand combination nobody has observed would be inventing a blend mode.
    """
    return (alpha1 & 3, (alpha1 >> 2) & 3, (alpha1 >> 4) & 3,
            (alpha1 >> 6) & 3, (alpha1 >> 32) & 0xFF)


def _is_zero(operand):
    """`A`/`B`/`D` encode zero as 2; 3 is reserved and the GS reads it as zero."""
    return operand >= ZERO


def reduces_to_source(alpha1):
    """Does `(A - B) * C + D` collapse to `Cs`, independently of any alpha?

    **Derived from the equation, never matched against a table of observed
    encodings.** Three ways it can collapse, and all three occur in the corpus:

    * `A == B` — the difference is zero, so the result is `D`, and the
      material is opaque exactly when `D` is `Cs`. This is `(0x00, 0)`, 0.00%
      of Generation 1 and present in Generation 2/3.
    * `C` is `FIX` at unity with `A = Cs`, `B = Cd`, `D = Cd` — the classic
      `(Cs - Cd) + Cd`. This is `(0x64, 128)`: **87.44%** of Generation 1.
    * `C` is `FIX` at unity with `A = Cs` and `B` and `D` both zero — plain
      `Cs`. This is `(0xA8, 128)`, which the Generation 2/3 table does not
      contain and which a table-based reader therefore calls a blend.
    * `C` is `FIX` at zero — the product vanishes and the result is `D`.

    Anything whose `C` selects `As` or `Ad` genuinely depends on a per-texel
    alpha and cannot be decided here, so it blends. That is the honest answer
    rather than a guess: the register says the draw varies with alpha.
    """
    a, b, c, d, fix = blend(alpha1)
    if a == b:                       # (A - A) * C + D  ==  D
        return d == CS
    if c == FIX and fix == 0:        # (A - B) * 0 + D  ==  D
        return d == CS
    if c == FIX and fix == FIX_UNITY:
        if a == CS and b == CD and d == CD:
            return True              # (Cs - Cd) + Cd
        if a == CS and _is_zero(b) and _is_zero(d):
            return True              # Cs
    return False


def blend_rule(alpha1):
    """`(equation, opacity)`: what the blend does, in words a renderer has.

    `equation` is `"replace"`, `"over"` (mix toward the source), `"add"`,
    `"subtract"` (the source darkens what is behind it), or `""` for any
    combination none of these states. `opacity` is the constant factor, 0..1,
    where the register names `FIX`; it is None where the texel's own alpha
    decides. **The two are alternatives**: with `FIX` the texture's alpha is
    not read, which is how half-transparent glass wears an opaque picture.

    These forms are every one the tracks of Burnout 2 to Dominator hold (2026-12-23,
    47,172 materials of seven retail NTSC-U builds): only wires subtract.
    """
    a, b, c, d, fix = blend(alpha1)
    if reduces_to_source(alpha1):
        return "replace", None
    factor = fix / float(FIX_UNITY) if c == FIX else None
    if c not in (AS, FIX) or d != CD:
        return "", None
    if a == CS and b == CD:
        return "over", factor
    if a == CS and _is_zero(b):
        return "add", factor
    if _is_zero(a) and b == CS:
        return "subtract", factor
    return "", None


def transparency(alpha1, test1):
    """`"OPAQUE"`, `"MASK"` or `"BLEND"` — what the material *declares*.

    The order is the hardware's own pipeline. `ALPHA_1` runs **after** the
    alpha test, so a material that blends is `BLEND` whatever its test says.
    Where `AREF` is 0 — which it is on every Generation 2/3 material measured
    and on the great majority of Generation 1's — that is exact rather than a
    preference, because the only texels the test removes are ones a blend
    contributes nothing for anyway.
    """
    if not reduces_to_source(alpha1):
        return "BLEND"
    enabled, compare, _ref = alpha_test(test1)
    return "MASK" if enabled and compare in CUTOUT_TESTS else "OPAQUE"


def alpha_cutoff(test1):
    """The cut-off as a 0..1 fraction in glTF's `>=` sense, or `None`.

    The GS tests `alpha > AREF` and glTF tests `alpha >= alphaCutoff`, so the
    exact translation of `GREATER` is the next representable step,
    `(AREF + 1) / 255`. `GEQUAL` needs no step. **This is arithmetic, not a
    choice**: the 0.5 default that preceded it discarded 6,639,463 of
    49,335,242 cut-out texels on Generation 2/3 — 13.46%, concentrated in the
    antialiased edge of every road marking and sign.
    """
    enabled, compare, ref = alpha_test(test1)
    if not enabled or compare not in CUTOUT_TESTS:
        return None
    return (ref + (0 if compare == "GEQUAL" else 1)) / 255.0


def blend_rgb(alpha1, source_rgb, destination_rgb, source_alpha, destination_alpha):
    """Evaluate the GS blend equation in native byte units, without rounding.

    Alpha 128 is unity, independently of coverage represented elsewhere.
    Returns unclamped floating RGB; quantization, framebuffer format, dithering,
    PABE, and COLCLAMP/wrap are separate stages and are not inferred here.
    """
    a, b, c, d, fixed = blend(alpha1)
    source = tuple(source_rgb)
    destination = tuple(destination_rgb)
    if len(source) != 3 or len(destination) != 3:
        raise ValueError("GS blend requires three source and destination channels")
    values = (source, destination, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    if c == 3:
        raise ValueError("Reserved GS alpha multiplier selector")
    factor = (source_alpha, destination_alpha, fixed)[c] / FIX_UNITY
    return tuple((values[a][i] - values[b][i]) * factor + values[d][i]
                 for i in range(3))


def alpha_passes(test1, value):
    """The alpha comparison before blending, in native byte units."""
    enabled, comparison, reference = alpha_test(test1)
    if not enabled:
        return True
    return {
        "NEVER": lambda: False, "ALWAYS": lambda: True,
        "LESS": lambda: value < reference, "LEQUAL": lambda: value <= reference,
        "EQUAL": lambda: value == reference, "GEQUAL": lambda: value >= reference,
        "GREATER": lambda: value > reference, "NOTEQUAL": lambda: value != reference,
    }[comparison]()


def alpha_write_channels(test1, value, *, mask_alpha=False, mask_z=False):
    """Permitted (RGB, alpha, depth) writes after alpha test and write masks.

    Destination-alpha and depth tests can still reject these writes; this
    function deliberately does not invent framebuffer state or coverage.
    """
    rgb, alpha, depth = True, True, True
    if not alpha_passes(test1, value):
        rgb, alpha, depth = {
            "KEEP": (False, False, False), "FB_ONLY": (True, True, False),
            "ZB_ONLY": (False, False, True), "RGB_ONLY": (True, False, False),
        }[alpha_fail(test1)]
    return rgb, alpha and not mask_alpha, depth and not mask_z



def _rgba8(values, name):
    values=tuple(values)
    if len(values)!=4 or any(type(v) is not int or not 0 <= v <= 255 for v in values):
        raise ValueError(name+" requires four native unsigned byte channels")
    return values


def modulate_rgba(vertex_rgba, texel_rgba, *, texture_alpha):
    """PS2 GS MODULATE in byte units, with explicit TEX0.TCC.

    Inputs are post-GIF packed vertex bytes and a sampled native texel.
    Saturate each product>>7; TCC=false preserves the vertex alpha.
    Sampling/filtering, interpolation, fog and tests are separate stages.
    Native alpha128 is unity; decoded display alpha is not a valid substitute.
    """
    return texture_function_rgba(vertex_rgba,texel_rgba,
                                 function=0,texture_alpha=texture_alpha)


def modulate_rgba_fixed7(vertex_rgba_fixed7, texel_rgba, *, texture_alpha):
    """MODULATE with seven fractional vertex-color bits retained.

    Explicit nonnegative channels span0..255*128; sampled texels remain
    native bytes. Products saturate after >>14; TCC=false takes vertex
    alpha >>7. This arithmetic stage does not recover triangle interpolation
    or the native scanline setup and rounding. Packed-byte callers continue
    to use modulate_rgba.
    """
    try:vertex=tuple(vertex_rgba_fixed7)
    except TypeError as error:
        raise ValueError('Fixed7 vertex RGBA requires four integer channels') from error
    if len(vertex)!=4 or any(type(v) is not int or not 0<=v<=255*128 for v in vertex):
        raise ValueError('Fixed7 vertex RGBA requires four channels in0..32640')
    try:texel=_rgba8(texel_rgba,'Sampled RGBA')
    except TypeError as error:
        raise ValueError('Sampled RGBA requires four native byte channels') from error
    if type(texture_alpha) is not bool:
        raise ValueError('Texture alpha requires an explicit boolean')
    result=tuple(min(255,(v*t)>>14) for v,t in zip(vertex,texel))
    return result if texture_alpha else result[:3]+(vertex[3]>>7,)


def blend_rgba32(alpha1, source_rgba, destination_rgba, *, colclamp, pabe, fba):
    """PSMCT32 GS blend/write arithmetic for an already accepted fragment.

    ABE must be enabled; alpha/depth/destination-alpha tests and write masks
    must already permit the write. This finite stage applies signed product
    >>7 rounding, PABE's source-alpha bit7 gate, COLCLAMP clamp/wrap, then
    FBA's stored alpha bit. The blend equation changes RGB, not stored alpha.
    No framebuffer format, fog, dithering, sampling or coverage is inferred.
    Sixty-four isolated native GS pixel cases corroborate this bounded stage.
    """
    source=_rgba8(source_rgba,"Source RGBA")
    destination=_rgba8(destination_rgba,"Destination RGBA")
    if type(alpha1) is not int or not 0 <= alpha1 < 1<<64:
        raise ValueError("ALPHA requires an unsigned64 register word")
    if any(type(v) is not bool for v in (colclamp,pabe,fba)):
        raise ValueError("COLCLAMP, PABE and FBA require explicit bools")
    a,b,c,d,fixed=blend(alpha1)
    if 3 in (a,b,c,d):
        raise ValueError("Reserved GS blend selector is outside this stage's domain")
    colors=(source[:3],destination[:3],(0,0,0))
    factor=(source[3],destination[3],fixed)[c]
    if pabe and not source[3]&128:
        rgb=source[:3]
    else:
        rgb=tuple((((colors[a][i]-colors[b][i])*factor)>>7)+colors[d][i] for i in range(3))
    rgb=tuple(min(255,max(0,v)) if colclamp else v&255 for v in rgb)
    return rgb+(source[3]|(128 if fba else 0),)


def sample_bilinear_clamp_rgba32(image, width, height, uv16):
    """Sample native RGBA bytes with GS UV12.4 coordinates and clamp mode.

    TEX1 linear filtering subtracts half a texel, then performs horizontal
    and vertical signed integer lerps separately using four fractional bits.
    Native alpha bytes are retained. This finite PSMCT32 sampler excludes
    ST/Q interpolation, mip selection, other addressing modes and formats.
    Sixty-four native GS witnesses cover interior fractions and clamp edges.
    """
    if (type(width) is not int or type(height) is not int or
            not 1 <= width <= 2048 or not 1 <= height <= 2048):
        raise ValueError("Image extent requires positive integer dimensions up to 2048")
    if not isinstance(image, (bytes, bytearray, memoryview)):
        raise ValueError("Image requires width times height native RGBA bytes")
    if memoryview(image).nbytes != width * height * 4:
        raise ValueError("Image requires width times height native RGBA bytes")
    # Index bytes, never a caller's signed or multibyte view elements.
    image = bytes(image)
    uv16 = tuple(uv16)
    if len(uv16) != 2 or any(type(v) is not int or not 0 <= v <= 0x3fff for v in uv16):
        raise ValueError("UV12.4 requires two unsigned fourteen-bit integers")
    x, y = (v - 8 for v in uv16)
    ix, iy = x // 16, y // 16
    fx, fy = x & 15, y & 15
    def pixel(dx, dy, channel):
        px = min(width - 1, max(0, ix + dx))
        py = min(height - 1, max(0, iy + dy))
        return image[(py * width + px) * 4 + channel]
    def lerp(a, b, fraction):
        return a + (((b - a) * fraction) >> 4)
    return tuple(lerp(lerp(pixel(0, 0, c), pixel(1, 0, c), fx),
                      lerp(pixel(0, 1, c), pixel(1, 1, c), fx), fy)
                 for c in range(4))


def fragment_rgba32(source_rgba, destination_rgba, source_z, destination_z, *,
                    test1, alpha1, framebuffer_mask, z_mask,
                    abe, colclamp, pabe, fba, depth_bits=32):
    '''Apply explicit PSMCT32 with PSMZ32/PSMZ24 fragment tests, blending and writes.

    Input RGBA is already packed, textured and fogged; depths are unsigned32
    post-rasterization values. TEST controls alpha, destination-alpha bit7
    and depth acceptance. AFAIL can retain individual color/depth channels;
    FBMSK preserves individual framebuffer bits. ZTE=false also disables
    depth writes. FBA affects stored alpha after tests/blending, never DATE.
    Return (stored RGBA, stored depth), retaining the destination on rejection.

    Explicit depth_bits24 clamps source depth to0xffffff, compares against
    destination low24bits and preserves its backing high byte on writes.
    The default32 retains the original full-word contract.128 isolated native
    PSMZ24 controls agree; this is bounded emulator evidence, not hardware proof.
    Coverage, interpolation, texture/fog production, other framebuffer/depth
    formats, antialiasing and dithering are outside this explicit finite stage.
    No register, destination state or primitive blend flag is inferred.
    '''
    source = _rgba8(source_rgba, 'Source RGBA')
    destination = _rgba8(destination_rgba, 'Destination RGBA')
    for name, value, bits in (('Source depth', source_z,32),
                              ('Destination depth',destination_z,32),
                              ('TEST',test1,19), ('ALPHA',alpha1,64),
                              ('Framebuffer mask',framebuffer_mask,32)):
        if type(value) is not int or not 0 <= value < 1 << bits:
            raise ValueError(name+' requires an unsigned%d value' % bits)
    if any(type(v) is not bool for v in (z_mask,abe,colclamp,pabe,fba)):
        raise ValueError('Fragment controls require explicit booleans')
    if type(depth_bits) is not int or depth_bits not in (24,32):
        raise ValueError('Depth storage requires explicit24 or32bits')
    compare_source = min(source_z,0xffffff) if depth_bits==24 else source_z
    compare_destination = destination_z & 0xffffff if depth_bits==24 else destination_z
    z_enabled, z_comparison = depth_test(test1)
    if z_enabled and not {'NEVER':False, 'ALWAYS':True,
                          'GEQUAL':compare_source >= compare_destination,
                          'GREATER':compare_source > compare_destination}[z_comparison]:
        return destination, destination_z
    if test1 & (1 << 14) and ((destination[3] >> 7) != ((test1 >> 15) & 1)):
        return destination, destination_z
    rgb_write, alpha_write, depth_write = alpha_write_channels(
        test1, source[3], mask_z=z_mask or not z_enabled)
    result = (blend_rgba32(alpha1,source,destination,colclamp=colclamp,
                           pabe=pabe,fba=fba) if abe else
              source[:3]+(source[3] | (128 if fba else 0),))
    keep = framebuffer_mask
    if not rgb_write:
        keep |= 0x00FFFFFF
    if not alpha_write:
        keep |= 0xFF000000
    stored = tuple((result[i] & (~(keep >> (8*i)) & 255)) |
                   (destination[i] & ((keep >> (8*i)) & 255)) for i in range(4))
    written_z = ((destination_z & 0xff000000) | compare_source) if depth_bits==24 else source_z
    return stored, written_z if depth_write else destination_z


def fog_rgba32(source_rgba, fog_rgb, factor, *, enabled):
    '''Apply explicit GS fog to packed RGBA bytes before fragment tests.

    FOGCOL is three native bytes; the vertex fog factor is an unsigned byte.
    Signed integer interpolation uses a denominator of256 with arithmetic
    right-shift rounding. Factor255 can therefore differ from the source by
    one RGB step. Alpha is retained. Disabled FGE is an explicit no-op after
    validating inputs. Coverage, interpolation and texture production are
    separate, as are framebuffer tests/blending and non32-bit formats.
    '''
    source = _rgba8(source_rgba, 'Source RGBA')
    fog = tuple(fog_rgb)
    if len(fog) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in fog):
        raise ValueError('Fog color requires three native unsigned byte channels')
    if type(factor) is not int or not 0 <= factor <= 255:
        raise ValueError('Fog factor requires a native unsigned byte')
    if type(enabled) is not bool:
        raise ValueError('Fog enable requires an explicit boolean')
    if not enabled:
        return source
    return tuple(fog[i]+(((source[i]-fog[i])*factor)>>8) for i in range(3))+source[3:]



def _sample_rgba32_fixed_uv16(image, width, height, uv16, *, clamp, linear):
    '''Shared owned-level sampler for bounded signed UV4 coordinates.'''
    if (type(width) is not int or type(height) is not int or
            not 1 <= width <= 2048 or not 1 <= height <= 2048 or
            width & (width-1) or height & (height-1)):
        raise ValueError('Image dimensions require powers of two up to2048')
    if not isinstance(image,(bytes,bytearray,memoryview)) or memoryview(image).nbytes != width*height*4:
        raise ValueError('Image requires width times height native RGBA bytes')
    image = bytes(image)
    try:
        uv16 = tuple(uv16)
    except TypeError as exc:
        raise ValueError('Fixed coordinates require two signed nineteen-bit UV4 integers') from exc
    if len(uv16) != 2 or any(type(v) is not int or not -(1 << 18) <= v < (1 << 18) for v in uv16):
        raise ValueError('Fixed coordinates require two signed nineteen-bit UV4 integers')
    if type(clamp) is not int or not 0 <= clamp < 1 << 44:
        raise ValueError('CLAMP requires an unsigned44-bit register word')
    if type(linear) is not bool:
        raise ValueError('Texture filtering requires an explicit linear boolean')
    axes = (((clamp & 3),(clamp >> 4) & 1023,(clamp >> 14) & 1023,width),
            ((clamp >> 2) & 3,(clamp >> 24) & 1023,(clamp >> 34) & 1023,height))
    for mode,minimum,maximum,size in axes:
        if mode == 2 and not 0 <= minimum <= maximum < size:
            raise ValueError('Region-clamp limits must lie inside the owned image')
        if mode == 3 and (minimum | maximum) >= size:
            raise ValueError('Region-repeat mask/OR offset extends outside the owned image')
    def address(value,axis):
        mode,minimum,maximum,size = axis
        if mode == 0:
            return value & (size-1)
        if mode == 1:
            return min(size-1,max(0,value))
        if mode == 2:
            return min(maximum,max(minimum,value))
        return (value & minimum) | maximum
    def pixel(x,y,channel):
        x,y = address(x,axes[0]),address(y,axes[1])
        return image[(y*width+x)*4+channel]
    if not linear:
        x,y = (v//16 for v in uv16)
        return tuple(pixel(x,y,c) for c in range(4))
    x,y = (v-8 for v in uv16)
    ix,iy,fx,fy = x//16,y//16,x&15,y&15
    def lerp(a,b,fraction):
        return a+(((b-a)*fraction)>>4)
    return tuple(lerp(lerp(pixel(ix,iy,c),pixel(ix+1,iy,c),fx),
                      lerp(pixel(ix,iy+1,c),pixel(ix+1,iy+1,c),fx),fy)
                 for c in range(4))

def sample_rgba32(image, width, height, uv16, *, clamp, linear):
    '''Sample an explicit native RGBA32 level with GS UV12.4 addressing.

    CLAMP is the actual44-bit register layout, with independent U/V repeat,
    clamp, region-clamp or region-repeat modes. Nearest uses the integer
    coordinate; linear subtracts half a texel and wraps/clamps each of four
    taps independently before signed integer lerps. Native alpha is retained.
    Image dimensions must be powers of two. Active region-clamp limits and
    region-repeat masks/OR offsets must stay within this owned image;
    external-VRAM aliases are refused.
    Five hundred twelve isolated native controls match all RGBA values,
    covering both filters and every U/V addressing-mode pair.
    No ST/Q conversion/interpolation, mip selection, TEXA/CLUT/other formats,
    texture function, fog, coverage or framebuffer state is inferred.
    '''
    try:
        uv16 = tuple(uv16)
    except TypeError as exc:
        raise ValueError('UV12.4 requires two unsigned fourteen-bit integers') from exc
    if len(uv16) != 2 or any(type(v) is not int or not 0 <= v <= 0x3FFF for v in uv16):
        raise ValueError('UV12.4 requires two unsigned fourteen-bit integers')
    return _sample_rgba32_fixed_uv16(image,width,height,uv16,clamp=clamp,linear=linear)


def sample_stq_rgba32(image, width, height, stq, *, clamp, linear):
    '''Project explicit interpolated binary32 STQ and sample an RGBA32 level.

    Coordinates are normalized GS S,T and positive Q, already interpolated
    at the sample; this function does not interpolate triangle attributes or
    select a mip. Scale S/T to signed16.16 texels, divide in binary32, then
    truncate toward zero and keep the four filter fraction bits. Signed
    coordinates address the same owned-image CLAMP modes as sample_rgba32.
    Finite projected coordinates are bounded to[-16384,16384)texels; Q0,
    nonfinite/overflow and exceptional conversion behavior are refused.
    One thousand twenty-four native point controls match exact RGBA across
    eight positive Q values, signed/outside coordinates and all16 address-mode
    pairs under both filters. This does not establish triangle interpolation.
    TEXA/CLUT/other formats, texture function and framebuffer remain separate.
    '''
    uv16,_ = _project_stq_uv16(width,height,stq)
    return _sample_rgba32_fixed_uv16(image,width,height,uv16,clamp=clamp,linear=linear)


def round_texel_words(s, t, q):
    '''Round one vertex's STQ binary32 words as the GS emulator does before drawing.

    PCSX2 v2.6.3 ``GSState::FlushPrim``, for a textured draw with FST off that
    is a sprite or whose vertices all share one Z: S and T each clear their
    low ``min(9 + max(eX, eQ) - eX, 23)`` mantissa bits, where ``eX`` and
    ``eQ`` are the biased exponents of that coordinate and of Q; Q clears its
    low 8. Signs and exponents are untouched, so zero stays zero, a negative
    coordinate stays negative, and a denormal (exponent 0) loses every
    mantissa bit the shift reaches. A word whose exponent is 0xFF (infinity
    or NaN) is masked like any other, exactly as the software reference of
    the parity checks does, which has no special case: a
    NaN can lose its mantissa and become an infinity. Copied from that
    reference (2026-12-11): with it the
    production exact-barycentric CPU loop over the 32 patterned sky controls
    goes from 1,324 color and 7 depth differences against the native emulator
    bytes to 2 and 0. Equal-to-this-emulator evidence, not hardware. The
    caller decides when the rule applies; nothing here sees the draw.
    '''
    words = (s, t, q)
    if any(type(w) is not int or not 0 <= w <= 0xFFFFFFFF for w in words):
        raise ValueError('Texel rounding requires three unsigned 32-bit STQ words')
    es, et, eq = ((w >> 23) & 0xFF for w in words)

    def rounded(word, exponent):
        return word & ~((1 << min(9 + (max(exponent, eq) - exponent), 23)) - 1) & 0xFFFFFFFF

    return (rounded(s, es), rounded(t, et), q & ~0xFF & 0xFFFFFFFF)


def round_texel_coordinates(stq):
    ''':func:`round_texel_words` for three binary32 values held as floats.

    Each finite value must be a binary32 number exactly (it packs to a word
    and unpacks to the same value): the rule is defined on words, so a value
    that would first need rounding to binary32 is refused rather than rounded
    here. The sky clip (``skylighting.clip_sky_strip``) rounds every
    operation to binary32 toward zero, so its ``ClippedSkyVertex.stq`` values
    already are binary32 numbers held in float64; the only rounding to
    binary32 on that path happens in the clip, before this mask. A non-finite
    value (infinity, NaN) goes through the same word rule: an infinity stays
    one, a NaN keeps or loses mantissa bits as its word says.
    '''
    import math
    import struct
    try:
        values = tuple(stq)
    except TypeError as exc:
        raise ValueError('Texel rounding requires three binary32 STQ values') from exc
    if len(values) != 3:
        raise ValueError('Texel rounding requires three binary32 STQ values')
    words = []
    for value in values:
        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError('Texel rounding requires three binary32 STQ values') from exc
        try:
            word = struct.unpack('<I', struct.pack('<f', value))[0]
        except OverflowError as exc:
            raise ValueError('Texel rounding requires binary32-range STQ values') from exc
        if math.isfinite(value) and struct.unpack('<f', struct.pack('<I', word))[0] != value:
            raise ValueError('Texel rounding requires values that are binary32 numbers exactly')
        words.append(word)
    out = round_texel_words(*words)
    return tuple(struct.unpack('<f', struct.pack('<I', word))[0] for word in out)


def texture_function_rgba(vertex_rgba, texel_rgba, *, function, texture_alpha):
    '''Apply an explicit GS texture function before fog/tests/blending.

    Inputs are already packed vertex bytes and sampled native RGBA bytes.
    Function0/1/2/3 selects MODULATE/DECAL/HIGHLIGHT/HIGHLIGHT2; TEX0.TCC
    is an explicit boolean. The texture stage saturates RGB and computed
    alpha to bytes before later framebuffer COLCLAMP/blending. Highlight
    RGB adds the original vertex alpha, including when TCC is disabled.
    No texture lookup, interpolation, TEXA, fog or framebuffer state is
    inferred. These are native alpha units, not display coverage.
    Two thousand forty-eight native controls match exact RGBA, including
    half-strength blends that distinguish pre-blend texture saturation.
    '''
    try:
        vertex = _rgba8(vertex_rgba,'Vertex RGBA')
        texel = _rgba8(texel_rgba,'Texel RGBA')
    except (TypeError, OverflowError) as exc:
        raise ValueError('Texture inputs require four native unsigned byte channels') from exc
    if type(function) is not int or not 0 <= function <= 3:
        raise ValueError('Texture function requires an explicit GS selector0..3')
    if type(texture_alpha) is not bool:
        raise ValueError('Texture alpha requires explicit TEX0.TCC bool')
    if function == 0:
        result = tuple(min(255,(v*t)>>7) for v,t in zip(vertex,texel))
        return result if texture_alpha else result[:3]+vertex[3:]
    if function == 1:
        return texel[:3]+(texel[3] if texture_alpha else vertex[3],)
    rgb = tuple(min(255,((vertex[i]*texel[i])>>7)+vertex[3]) for i in range(3))
    alpha = vertex[3] if not texture_alpha else (
        min(255,texel[3]+vertex[3]) if function == 2 else texel[3])
    return rgb+(alpha,)

def project_stq_uv16(width, height, stq):
    """Project finite STQ to GS UV16 coordinates and retain binary32 Q."""
    import math
    import struct
    if (type(width) is not int or type(height) is not int or
            not 1 <= width <= 2048 or not 1 <= height <= 2048 or
            width & (width-1) or height & (height-1)):
        raise ValueError('Image dimensions require powers of two up to2048')
    def f32(value):
        try:
            value = struct.unpack('<f',struct.pack('<f',float(value)))[0]
        except (TypeError,ValueError,OverflowError,struct.error) as exc:
            raise ValueError('STQ requires finite binary32 arithmetic') from exc
        if not math.isfinite(value):
            raise ValueError('STQ requires finite binary32 arithmetic')
        return value
    try:
        values = tuple(f32(v) for v in stq)
    except TypeError as exc:
        raise ValueError('STQ requires three finite binary32 values') from exc
    if len(values) != 3 or values[2] <= 0:
        raise ValueError('STQ requires three finite binary32 values and positive Q')
    s,t,q = values
    uv16 = []
    for value,size in ((s,width),(t,height)):
        projected = f32(f32(value*size*65536)/q)
        if not -(1 << 30) <= projected < (1 << 30):
            raise ValueError('Projected STQ exceeds the finite supported texel domain')
        uv16.append(math.trunc(projected)//4096)
    return tuple(uv16),q

# Retain the internal spelling for existing SDK callers.
_project_stq_uv16 = project_stq_uv16

def _mip_clamp_inputs(levels, width, height, uv16, tex1, *, constant):
    if type(tex1) is not int or not 0 <= tex1 < 1 << 44:
        raise ValueError('TEX1 requires an unsigned44-bit register word')
    if bool(tex1 & 1) != constant:
        raise ValueError('Mip LCM selector does not match the requested coordinate stage')
    maximum = (tex1 >> 2) & 7
    mode = (tex1 >> 6) & 7
    if maximum > 6 or mode > 5:
        raise ValueError('Reserved mip level or minification filter')
    if (type(width) is not int or type(height) is not int or
            not 1 <= width <= 2048 or not 1 <= height <= 2048 or
            width & (width-1) or height & (height-1)):
        raise ValueError('Image dimensions require powers of two up to2048')
    try:
        levels = tuple(levels)
        uv16 = tuple(uv16)
    except TypeError as exc:
        raise ValueError('Mip chain and UV12.4 require explicit sequences') from exc
    if len(levels) != maximum+1:
        raise ValueError('Mip chain must contain exactly MXL+1 owned levels')
    if len(uv16) != 2 or any(type(v) is not int or not 0 <= v <= 0x3FFF for v in uv16):
        raise ValueError('UV12.4 requires two unsigned fourteen-bit integers')
    for level,image in enumerate(levels):
        if (not isinstance(image,(bytes,bytearray,memoryview)) or
                memoryview(image).nbytes != max(1,width>>level)*max(1,height>>level)*4):
            raise ValueError('Each owned mip requires its complete native RGBA bytes')
    bias = (tex1 >> 32) & 4095
    if bias & 2048:
        bias -= 4096
    return levels,uv16,maximum,mode,bias

def _sample_mip_clamp_fixed(levels, width, height, uv16, mode, linear, lod, *, clamp=5):
    if mode < 2:
        selected,fraction = 0,0
    elif mode in (2,4):
        selected,fraction = (lod+32768)//65536,0
    else:
        selected,fraction = lod//65536,lod&65535
    def at(level):
        return _sample_rgba32_fixed_uv16(
            levels[level],max(1,width>>level),max(1,height>>level),
            tuple(v>>level for v in uv16),clamp=clamp,linear=linear)
    first = at(selected)
    if not fraction:
        return first
    second = at(selected+1)
    return tuple(a+(((b-a)*fraction)>>16) for a,b in zip(first,second))

def sample_mip_clamp_rgba32(levels, width, height, uv16, *, tex1):
    '''Sample an explicit owned RGBA32 mip chain with constant GS LOD.

    TEX1.LCM must be1. K is its signed12-bit bias in sixteenths of a level;
    MXL caps the declared chain. All six nonreserved MMIN modes and explicit
    MMAG are supported. Level coordinates scale before the half-texel shift;
    nearest-mip selection rounds at half a level, while trilinear interpolates
    separately sampled RGBA with signed integer rounding. Edge clamp is fixed.
    Native alpha bytes are retained; no level generation or VRAM alias exists.
    All1056 isolated constant-LOD controls at aligned screen positions agree;
    dense/permuted controls retain96 blue/alpha software-lane discrepancies
    each. MXL3 square chains were witnessed; other chain shapes/limits are
    reference support, not separately measured native coverage.

    This explicit UV12.4 point stage excludes automatic Q-based LOD, triangle
    interpolation, region addressing, TEXA, other formats and framebuffer state.
    '''
    levels,uv16,maximum,mode,bias = _mip_clamp_inputs(
        levels,width,height,uv16,tex1,constant=True)
    linear = bool((tex1 >> 5) & 1) if bias <= 0 else mode in (1,4,5)
    lod = min(maximum*65536,max(0,bias*4096))
    return _sample_mip_clamp_fixed(levels,width,height,uv16,mode,linear,lod)

def sample_stq_mip_clamp_rgba32(levels, width, height, stq, *, tex1):
    '''Project explicit interpolated STQ and sample an owned RGBA32 mip chain.

    TEX1.LCM must be0. Positive binary32 Q, signed K and L select a finite
    reference LOD: -log2(Q)*2**L+K/16, clamped to MXL. Quantization uses
    nearest-even sixteen fraction bits. Magnification/minification filter
    choice occurs at LOD0; spatial taps use the same edge-clamp contract.

    Of4608 isolated native point controls4574 match RGBA exactly; remaining34
    trilinear controls differ by at most one byte step. Power-of-two Q and
    nontrilinear controls match exactly. The mathematical log2 reference is
    not a hardware or emulator logarithm approximation. This excludes
    triangle STQ interpolation, region addressing, TEXA/other formats,
    automatic scene/pass state and a full framebuffer/viewport claim.
    '''
    import math
    import struct
    uv16,q = _project_stq_uv16(width,height,stq)
    # Signed projected coordinates are allowed; the common chain validator
    # checks UV shape/dimensions using a neutral unsigned coordinate pair.
    levels,_,maximum,mode,bias = _mip_clamp_inputs(
        levels,width,height,(0,0),tex1,constant=False)
    def f32(value):
        return struct.unpack('<f',struct.pack('<f',value))[0]
    lod_value = f32(f32(-math.log2(q))*(1 << ((tex1>>19)&3))+bias/16)
    linear = bool((tex1 >> 5) & 1) if lod_value <= 0 else mode in (1,4,5)
    lod = round(min(maximum,max(0,lod_value))*65536)
    return _sample_mip_clamp_fixed(levels,width,height,uv16,mode,linear,lod)


def sample_mip_rgba32(levels,width,height,uv16,*,tex1,clamp):
    '''Explicit owned RGBA32 constant-LOD sampling with repeat0 or edge-clamp5.

    This finite material reference shares TEX1/filter/chain validation with
    the established edge-clamp contract. No region modes or VRAM aliases.
    Repeat addressing applies independently to every spatial tap at its mip
    level, including half-texel seams. Native qualification is separate from
    mathematical reference support; no automatic image/scene acquisition.
    '''
    if type(clamp) is not int or clamp not in (0,5):
        raise ValueError('Mip sampling requires explicit repeat0 or edge-clamp5')
    levels,uv16,maximum,mode,bias=_mip_clamp_inputs(levels,width,height,uv16,tex1,constant=True)
    linear=bool((tex1>>5)&1) if bias<=0 else mode in (1,4,5)
    lod=min(maximum*65536,max(0,bias*4096))
    return _sample_mip_clamp_fixed(levels,width,height,uv16,mode,linear,lod,clamp=clamp)


def sample_stq_mip_rgba32(levels,width,height,stq,*,tex1,clamp):
    '''Finite explicit STQ/QLOD reference over repeat0 or edge-clamp5 mips.

    Positive binary32 Q drives the existing mathematical log2 reference;
    signed projected UV4 is scaled at each selected level before tap addressing.
    This does not infer texture bindings or reproduce private GS logarithms.
    '''
    import math
    import struct
    if type(clamp) is not int or clamp not in (0,5):
        raise ValueError('Mip sampling requires explicit repeat0 or edge-clamp5')
    uv16,q=_project_stq_uv16(width,height,stq)
    levels,_,maximum,mode,bias=_mip_clamp_inputs(levels,width,height,(0,0),tex1,constant=False)
    def f32(value):return struct.unpack('<f',struct.pack('<f',value))[0]
    lod_value=f32(f32(-math.log2(q))*(1<<((tex1>>19)&3))+bias/16)
    linear=bool((tex1>>5)&1) if lod_value<=0 else mode in (1,4,5)
    lod=round(min(maximum,max(0,lod_value))*65536)
    return _sample_mip_clamp_fixed(levels,width,height,uv16,mode,linear,lod,clamp=clamp)

def expand_rgb24_alpha(rgb, texa):
    '''Expand owned RGB24 texels with an explicit native GS TEXA word.

    PSMCT24 has no storedalpha. TA0 (bits0..7) supplies it, except that
    AEM (bit15) selects zeroalpha for exactly black RGB. TA1 is not used
    by this24-bitformat. No displayalpha scaling, 16-bitalpha expansion,
    texture addressing/filtering or automatic draw-state lookup occurs.
    '''
    if type(texa) is not int or not 0<=texa<1<<64:
        raise ValueError('TEXA requires an explicit unsigned64 register word')
    if not isinstance(rgb,(bytes,bytearray,memoryview)):
        raise ValueError('RGB24 expansion requires an owned byte buffer')
    raw=bytes(rgb)
    if len(raw)%3:raise ValueError('RGB24 buffer must contain complete three-byte texels')
    alpha=texa&255;aem=bool(texa&(1<<15));out=bytearray(len(raw)//3*4)
    for index in range(len(raw)//3):
        color=raw[index*3:index*3+3]
        out[index*4:index*4+3]=color
        out[index*4+3]=0 if aem and color==b'\x00\x00\x00' else alpha
    return bytes(out)
