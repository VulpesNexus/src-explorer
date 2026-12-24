"""
srcsdk.bin.dwarf1 — DWARF version 1 debugging-information entries.

CodeWarrior for PS2 emits a singular `.debug` section holding a flat stream of
DIEs, each prefixed by its own byte length and linked to the next entry at the
same level by an AT_sibling reference. Nothing in modern tooling reads it:
pyelftools, GNU readelf and libdwarf all start at DWARF 2.

This is the SDK's reader. It is deliberately small — it walks the stream and
hands back tagged attribute maps — because the SDK's job is to interpret those
entries, not to re-implement a debugger. `Software/dwarf1/dwarf1.py` is a
separate, independently written parser of the same section; the two are
cross-checked against each other in the test suite, which is the only reason to
trust either.

Attribute encoding: a 2-byte code whose low nibble is the FORM and whose high
12 bits are the attribute NAME.
"""
import collections
import struct

FORM_ADDR, FORM_REF, FORM_BLOCK2, FORM_BLOCK4 = 0x1, 0x2, 0x3, 0x4
FORM_DATA2, FORM_DATA4, FORM_DATA8, FORM_STRING = 0x5, 0x6, 0x7, 0x8

TAGS = {
    0x0000: "padding",         0x0001: "array_type",
    0x0002: "class_type",      0x0003: "entry_point",
    0x0004: "enumeration_type",
    0x0005: "formal_parameter", 0x0006: "global_subroutine",
    0x0007: "global_variable", 0x0008: "label",
    0x000a: "label",           0x000b: "lexical_block",
    0x000c: "local_variable",  0x000d: "member",
    0x000f: "pointer_type",    0x0010: "reference_type",
    0x0011: "compile_unit",    0x0012: "string_type",
    0x0013: "structure_type",
    0x0014: "subroutine",      0x0015: "subroutine_type",
    0x0016: "typedef",         0x0017: "union_type",
    0x0018: "unspecified_parameters", 0x0019: "variant",
    0x001a: "common_block",    0x001b: "common_inclusion",
    0x001c: "inheritance",     0x001d: "inlined_subroutine",
    0x001e: "module",          0x001f: "ptr_to_member_type",
    0x0020: "set_type",        0x0021: "subrange_type",
    0x0022: "with_stmt",
    0x0023: "local_subroutine",
    0x4080: "lo_user",         0xffff: "hi_user",
}

ATTRS = {
    0x0010: "sibling",   0x0020: "location",   0x0030: "name",
    0x0050: "fund_type", 0x0060: "mod_fund_type", 0x0080: "mod_u_d_type",
    0x0090: "ordering",  0x00a0: "subscr_data",
    0x00c0: "bit_offset", 0x00d0: "bit_size",
    0x00f0: "element_list",
    0x0070: "user_def_type", 0x00b0: "byte_size", 0x0100: "stmt_list",
    0x0110: "low_pc",    0x0120: "high_pc",    0x0130: "language",
    0x0140: "member",    0x0150: "discr",      0x0160: "discr_value",
    0x0180: "visibility", 0x0190: "import",    0x01a0: "string_length",
    0x01b0: "comp_dir",  0x01c0: "const_value_string",
    0x01d0: "containing_type", 0x01e0: "default_value_addr",
    0x0200: "friends",   0x0210: "inline",     0x0220: "is_optional",
    0x0230: "lower_bound", 0x0240: "program",
    0x0250: "producer",  0x0260: "producer_alt", 0x0270: "protected",
    0x0280: "prototyped", 0x0290: "public",    0x02a0: "pure_virtual",
    0x02b0: "return_addr", 0x02e0: "specification",
    0x02f0: "start_scope", 0x0300: "stride_size", 0x0310: "upper_bound",
    0x0320: "virtual",   0x2000: "user_mangled_name",
    0x2300: "referenced_variables",
}

#: CodeWarrior's vendor attribute space (`0x2000`+). Two members are decoded
#: above; the rest are **named but not understood**, and the distinction is
#: deliberate — an attribute nobody has interpreted must still not be
#: anonymous, or a later audit cannot tell "we looked and it is vendor noise"
#: from "we never noticed this".
#:
#: Measured on the August 5 prototype: every one of these appears only on
#: `subroutine`/`global_subroutine`, always FORM_BLOCK2, and every payload
#: decodes as a DWARF-1 location expression based on register 29 — `$sp` in
#: the MIPS EE ABI. Two families by their constant's stride:
#:
#:   0x2040..0x20c0   `$sp + n * 0x10`, trailing 0x82   (16-byte slots)
#:   0x20d0..0x2170   `$sp + n * 0x04`, trailing 0x06   (4-byte slots)
#:
#: Their *counts decay monotonically* with the code, which is the shape of
#: "the Nth of something a function may have several of". What that something
#: is has not been established, so nothing here claims it.
VENDOR_UNINTERPRETED = tuple(
    [0x2010, 0x2020, 0x2030]
    + list(range(0x2040, 0x2180, 0x10)))

for _code in VENDOR_UNINTERPRETED:
    ATTRS.setdefault(_code, "user_%04x" % _code)
del _code

# DWARF 1 location-expression opcodes, only those the compiler actually emits
# for a class layout.
OP_REG, OP_BASEREG, OP_ADDR, OP_CONST, OP_DEREF2, OP_DEREF, OP_ADD = range(1, 8)

# The tags that can contain an inheritance or member entry.
AGGREGATES = ("class_type", "structure_type", "union_type")


class Dwarf1Error(Exception):
    pass


Die = collections.namedtuple("Die", "offset tag attrs end")


def _attr(blob, o):
    code = struct.unpack_from("<H", blob, o)[0]
    o += 2
    form = code & 0x000F
    name = ATTRS.get(code & 0xFFF0, "at_%#06x" % (code & 0xFFF0))
    if form in (FORM_ADDR, FORM_REF, FORM_DATA4):
        val = struct.unpack_from("<I", blob, o)[0]
        o += 4
    elif form == FORM_DATA2:
        val = struct.unpack_from("<H", blob, o)[0]
        o += 2
    elif form == FORM_DATA8:
        val = struct.unpack_from("<Q", blob, o)[0]
        o += 8
    elif form == FORM_STRING:
        e = blob.index(b"\0", o)
        val = blob[o:e].decode("latin1")
        o = e + 1
    elif form == FORM_BLOCK2:
        n = struct.unpack_from("<H", blob, o)[0]
        o += 2
        val = bytes(blob[o:o + n])
        o += n
    elif form == FORM_BLOCK4:
        n = struct.unpack_from("<I", blob, o)[0]
        o += 4
        val = bytes(blob[o:o + n])
        o += n
    else:
        raise Dwarf1Error("unknown attribute form %#x in code %#06x at %#x"
                          % (form, code, o - 2))
    return name, val, o


def dies(blob):
    """Walk the whole `.debug` stream in order.

    Entries shorter than 8 bytes are inter-entry padding, not DIEs; they are
    yielded with tag "padding" so a caller counting bytes can account for them
    rather than wondering where the stream went.
    """
    o, n = 0, len(blob)
    while o < n:
        start = o
        if n - o < 4:
            break
        length = struct.unpack_from("<I", blob, o)[0]
        if length < 8:
            yield Die(start, "padding", {}, start + max(length, 4))
            o = start + max(length, 4)
            continue
        end = start + length
        if end > n:
            raise Dwarf1Error("DIE at %#x claims %d bytes, past end of section"
                              % (start, length))
        tag = struct.unpack_from("<H", blob, o + 4)[0]
        o += 6
        attrs = {}
        while o < end:
            name, val, o = _attr(blob, o)
            attrs[name] = val
        yield Die(start, TAGS.get(tag, "tag_%#06x" % tag), attrs, end)
        o = end


#: DWARF 1 type modifiers, applied outermost-first in a mod_*_type block.
MOD_POINTER_TO, MOD_REFERENCE_TO, MOD_CONST, MOD_VOLATILE = 0x01, 0x02, 0x03, 0x04

MOD_NAMES = {MOD_POINTER_TO: "pointer to", MOD_REFERENCE_TO: "reference to",
             MOD_CONST: "const", MOD_VOLATILE: "volatile"}


def modified_type(block):
    """Decode an AT_mod_u_d_type block into (modifiers, base DIE offset).

    The block is a run of one-byte modifiers followed by a 4-byte reference to
    the type they modify: `01 84f51600` is "pointer to the type at 0x0016F584".
    Returns (None, None) for a block this does not understand, so an
    unrecognised encoding is never silently read as a direct type.
    """
    if not block or len(block) < 5:
        return None, None
    mods = list(block[:-4])
    if any(m not in MOD_NAMES for m in mods):
        return None, None
    return mods, struct.unpack("<I", block[-4:])[0]


def element_list(block):
    """Decode an AT_element_list block into [(value, name), ...].

    An enumeration's members are a packed run of `int32 value` followed by a
    NUL-terminated name, repeated until the block ends. The block is
    self-delimiting — its length comes from the FORM_BLOCK4 header — so this
    needs none of the shape-guessing an unanchored scan of the section would.

    **This is the enum body.** Without it an `enumeration_type` DIE carries a
    name and a size and nothing else, which is why 3,651 enums sat in the type
    database with zero members while their enumerators were four bytes away.
    Returns [] for a block that does not decode cleanly, so a truncated list is
    never reported as a complete short one.
    """
    out = []
    o, n = 0, len(block)
    while o + 4 < n:
        value = struct.unpack_from("<i", block, o)[0]
        end = block.find(b"\0", o + 4)
        if end < 0:
            return []
        out.append((value, block[o + 4:end].decode("latin1")))
        o = end + 1
    return out if o == n else out


#: AT_subscr_data format codes. The letters are the DWARF 1 spelling: `FT` a
#: fundamental index type, `UT` a user-defined one, then the low and high
#: bounds as `C` (a constant) or `X` (a location expression).
FMT_FT_C_C, FMT_FT_C_X, FMT_FT_X_C, FMT_FT_X_X = 0x0, 0x1, 0x2, 0x3
FMT_UT_C_C, FMT_UT_C_X, FMT_UT_X_C, FMT_UT_X_X = 0x4, 0x5, 0x6, 0x7
FMT_ET = 0x8

Subscript = collections.namedtuple("Subscript", "index_type low high")


def subscript_data(block):
    """Decode an AT_subscr_data block into ([Subscript, ...], element attr).

    This is **an array's dimensions**, and it is the largest single thing the
    reader used to discard: 26,001 `array_type` DIEs in the August 5 build
    carry one, and without it an array member has a type and no extent.

    A block is a run of dimensions, each introduced by a format byte, ending
    with `FMT_ET` and the element type as an ordinary attribute. All 26,001
    observed blocks are `FMT_FT_C_C` — a fundamental index type with constant
    bounds — but the other seven formats put a *location expression* where a
    bound goes, so they are refused rather than misread as constants.

    Returns (None, None) for anything this does not understand.
    """
    dims, o, n = [], 0, len(block)
    while o < n:
        fmt = block[o]
        o += 1
        if fmt == FMT_ET:
            if o >= n:
                return None, None
            try:
                name, val, o = _attr(block, o)
            except (struct.error, ValueError, Dwarf1Error):
                return None, None
            return dims, (name, val)
        if fmt == FMT_FT_C_C:
            if o + 10 > n:
                return None, None
            index_type = struct.unpack_from("<H", block, o)[0]
            low, high = struct.unpack_from("<ii", block, o + 2)
            dims.append(Subscript(index_type, low, high))
            o += 10
            continue
        # A non-constant bound is a location expression, and reading one as an
        # integer would invent an extent. Refuse.
        return None, None
    return None, None


def referenced_variables(block):
    """Decode an AT_referenced_variables block into a list of DIE offsets.

    **CodeWarrior recorded which variables each function touches**, as a packed
    array of 4-byte references to `global_variable` and `local_variable` DIEs.
    On the August 5 prototype all 4,925 references in 1,412 subroutines resolve
    to a DIE, and every target is one of those two tags — so this is a
    function-to-data edge list emitted by the compiler, not a heuristic.

    That matters because the project has been rebuilding this edge by hand:
    `lui`/`addiu` pair scanning, `$gp`-relative window analysis and the retail
    correlators all exist to answer "which globals does this function use?".
    For the three builds carrying `.debug`, the compiler already answered it.

    A variable referenced by several functions appears in each of their lists,
    so these are *uses*, not ownership — `errorModule` is named by
    `_rwErrorOpen`, `_rwErrorClose` and `RwErrorSet` alike.
    """
    if not block or len(block) % 4:
        return []
    return list(struct.unpack("<%dI" % (len(block) // 4), block))


class _Unbounded(object):
    """`char x[]` — an array that declares no extent."""

    def __repr__(self):
        return "UNBOUNDED"

    def __bool__(self):
        return False

    __nonzero__ = __bool__


#: An array whose declared extent is empty, distinct from one this cannot read.
#: CodeWarrior emits `[0, -1]` for an incomplete array type, and 22 of the
#: August 5 build's 26,001 arrays are that. **"No extent" is a fact and
#: "could not decode" is a defect**; returning None for both would have put 22
#: successful reads into the failure column and hidden the difference.
UNBOUNDED = _Unbounded()


def array_length(block):
    """Total element count from an AT_subscr_data block.

    DWARF 1 bounds are inclusive, so `[0, 60]` is 61 elements; dimensions
    multiply. Returns `UNBOUNDED` for an array declaring no extent, and None
    only when the block genuinely does not decode.
    """
    dims, _element = subscript_data(block)
    if not dims:
        return None
    total = 1
    for dim in dims:
        if dim.high < dim.low:
            return UNBOUNDED
        total *= dim.high - dim.low + 1
    return total


def const_offset(block):
    """Decode a `OP_CONST k; OP_ADD` layout expression to the integer k.

    This is the form CodeWarrior uses for the position of a base class inside
    its derived class, and for a data member's position inside its struct.
    Returns None for any other expression — an unrecognised layout must not be
    silently read as offset zero.
    """
    if len(block) == 6 and block[0] == OP_CONST and block[5] == OP_ADD:
        return struct.unpack_from("<I", block, 1)[0]
    return None
