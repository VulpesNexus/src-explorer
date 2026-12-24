"""EXPLORE surface. Read-only executable/module inspection through the SDK's
existing loader."""
from dataclasses import dataclass, field
from . import bootstrap
bootstrap.import_sdk()
from srcsdk.core.executable import Executable
from srcsdk.bin import container


#: What the machine numbers of the held programs are called (ELF's
#: ``e_machine``, and the PE header's for an Xbox 360 program).
PROCESSORS={8:'MIPS (PS2, PSP)',20:'PowerPC (GameCube)',40:'ARM (DS)',
            0x1F2:'PowerPC (Xbox 360)',0x14C:'x86 (Xbox)'}
#: The two containers that belong to one console and state no processor.
BY_CONTAINER={'XBE':'x86 (Xbox)','DOL':'PowerPC (GameCube)'}


@dataclass(frozen=True)
class ExecutableView:
    fields: tuple
    sections: tuple
    symbols: tuple
    symbol_count: int
    note: str
    data: bytes = field(repr=False)


def available(asset=None, opened=None):
    return bool(getattr(opened,'ok',False) or container.identify(getattr(asset,'blob',b'')) is not None)


def describe(asset=None, opened=None):
    """Return existing container sections/symbols, never inferred disassembly.

    Runs on a worker. Raises the SDK loader's refusal for malformed containers.
    Symbol rows cap at 50000; the original count and truncation are explicit.
    No file read, writes or process launch; caller supplies already-open data.
    """
    if not available(asset,opened):
        return None
    e=opened.executable if getattr(opened,'ok',False) else Executable(asset.blob,getattr(asset,'path','module'))
    symbols=e.symbols
    processor=PROCESSORS.get(e.machine) or BY_CONTAINER.get(e.container) or str(e.machine or 'not stated')
    fields=(('Format',str(e.container or e.format)),('Processor',processor),
            ('Byte order','little-endian' if e.little_endian else 'big-endian'),
            ('Starts at','0x%08X' % e.entry))
    sections=tuple((s.name,s.addr,s.off,s.size,s.flags,s.type) for s in e.sections)
    rows=tuple((s.name,s.addr,s.size,s.type,s.bind,s.shndx) for s in symbols[:50000])
    note=('The parts this program is made of, and the names it kept from its source. '
          'A released game usually kept none. SRC does not translate its code.')
    if len(symbols)>len(rows):
        note+=' The first %d of its %d names are listed.' % (len(rows),len(symbols))
    return ExecutableView(fields,sections,rows,len(symbols),note,e.data)


def section_bytes(view,index,offset=0,length=4096):
    """At most 4096 actual file bytes from one section; NOBITS returns empty."""
    if not 0<=index<len(view.sections):
        raise ValueError('Section index is out of range.')
    _,_,start,size,_,type_=view.sections[index]
    if offset<0 or length<0:
        raise ValueError('Byte offsets and lengths must be non-negative.')
    if type_==8 or offset>=size:
        return b''
    return view.data[start+offset:start+min(size,offset+min(length,4096))]
