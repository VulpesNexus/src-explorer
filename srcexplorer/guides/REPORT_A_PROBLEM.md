# Report a problem

A report is most useful when it says which game, which file, and what you expected to see.

1. Open the file that goes wrong.
2. Choose *File > Settings*, open the *Diagnostics* tab, press *Export diagnostic bundle…*, and save the *.zip*.
3. Open an issue on *https://github.com/VulpesNexus/src-explorer/issues*, attach the bundle, and add one or two sentences, with a screenshot if something looks wrong.

The bundle holds the program's version, your Windows version and graphics card, your settings, the log of the session, and what SRC refused to do and why. It holds no game data, no user name, and none of the folders above your files: only the name of a file, or of the game folder you opened. You can open the *.zip* and read all of it before you send it.

Please never send game files, disc images, or console BIOS files.

## Before you report

- **A car without some of its textures**: open the whole game instead of the single file or folder. The page names the file it is missing.
- **A black or empty 3D view**: update your graphics driver. *Help > About* names the graphics card SRC uses. To rule the driver out, let the processor draw instead: open a Command Prompt in the folder of *SRC Explorer.exe*, and type `set QT_OPENGL=software`, then `"SRC Explorer.exe"`.
- **No sound**: check the volume in the player, then Windows' own volume mixer.
