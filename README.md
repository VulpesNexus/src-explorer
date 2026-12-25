# ![SRC Explorer: your one-stop shop for everything Burnout](header.jpg)

Open a Burnout game and look at everything in it: cars in every color, tracks, textures, movies, music, sounds, fonts, text, and the bytes of any file. Everything you can see, you can export.

It only reads. Nothing here changes a game, a disc image, or a save.

**This is a beta.** A few mistakes are still likely, and [a report](srcexplorer/guides/REPORT_A_PROBLEM.md) of one helps.

## Get it

1. Download *SRC-Explorer-…-win64.zip* from [Releases](../../releases) and extract the whole folder.
2. Open *SRC Explorer.exe*. There is nothing to install.

The program is not signed, so Windows may ask the first time: choose *More info*, then *Run anyway*. *SHA256SUMS.txt*, beside the download, lets you check your copy.

It needs 64-bit Windows 10 or 11, and your own copy of a game: a disc image (*.iso*, *.bin*, *.img*, *.mdf*, *.cso*, *.gcm*, *.xiso*, or *.nds*) or a folder of extracted files. SRC Explorer contains no game data.

## What it opens

| Game | Consoles |
|---|---|
| *Burnout* | PlayStation 2, Xbox, GameCube |
| *Burnout 2: Point of Impact* | PlayStation 2, Xbox, GameCube |
| *Burnout 3: Takedown* | PlayStation 2, Xbox |
| *Burnout Legends* | PSP, Nintendo DS |
| *Burnout Revenge* | PlayStation 2, Xbox, Xbox 360 |
| *Burnout Dominator* | PlayStation 2, PSP |

[The builds SRC knows](srcexplorer/guides/BUILDS.md) lists every release, demo, and prototype by its number. *Burnout Paradise* and *Burnout CRASH!* use other formats and are not supported; [Credits and related projects](CREDITS.md) names tools for them.

3D scenes go out as glTF, which Blender opens without an add-on. Pictures go out as PNG, sounds as WAV, and movies as MKV.

## Guides

They are inside the program, under *Learn*, and [here](srcexplorer/guides). Start with [Getting started](srcexplorer/guides/GETTING_STARTED.md).

## Problems and questions

[Report a problem](srcexplorer/guides/REPORT_A_PROBLEM.md) says what to send. Please never attach game files.

## Credits and related projects

[CREDITS.md](CREDITS.md) says whose work made this one possible, and where to look for what SRC Explorer does not do, such as playing or changing the games.

## About this repository

It holds the source of each release, one commit for each. The work happens in a larger project, and this source is copied from it. [BUILDING.md](BUILDING.md) says how to run and build it, and [CONTRIBUTING.md](CONTRIBUTING.md) what happens to a pull request.

## License

GNU General Public License, version 3 or later: [LICENSE](LICENSE). The parts by others that the download holds, and their licenses, are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

SRC Explorer is an independent research project. It is not affiliated with or endorsed by Criterion Games or Electronic Arts. Burnout is a trademark of its owner.
