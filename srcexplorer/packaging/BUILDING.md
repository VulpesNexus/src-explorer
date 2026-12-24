# Building SRC Explorer from this source

This archive is the source of the SRC Explorer release it was published with: the modules in the executable, the SDK beside it, the guides, the drawings, and the scripts that build and package them.

## What you need

- 64-bit Windows 10 or 11, and Python 3.14.
- `PySide6` 6.11.2 and `PyInstaller` 6.22.2.
- *tools/ffmpeg/ffmpeg.exe*. It is not in the archive: build it from FFmpeg's own source with *tools/ffmpeg/acquire.py*, or copy the one from the release. *tools/ffmpeg/README.md* names the version and the options.

## Run it from source

```
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install PySide6==6.11.2 PyInstaller==6.22.2
.venv\Scripts\python -m srcexplorer
```

## Build the package

```
.venv\Scripts\python -m srcexplorer.packaging.build --surface explore --out build
.venv\Scripts\python -m srcexplorer.packaging.release --product build\SRCExplorer --out release
```

The first command writes the program, and the second adds the licenses, the notices, and FFmpeg, checks the result, and writes the archives and their SHA-256 digests.

## Replacing Qt or FFmpeg

Qt, Qt for Python, and the FFmpeg libraries Qt Multimedia uses are ordinary DLLs in *_internal/PySide6*, and *tools/ffmpeg/ffmpeg.exe* is an ordinary program. Each can be replaced with your own compatible build.
