"""srcsdk.bin — L1 binary primitives.

  binio    endian-aware, bounds-checked reader/writer (every codec sits on it)
  elf      ELF/IRX loading
  isa      MIPS R3000/R5900 disassembly
  rwchunk  RenderWare binary-stream chunk tree
"""
from .binio import (  # noqa: F401
    BinaryReader, BinaryWriter, BinaryError, OutOfBounds, LE, BE)
