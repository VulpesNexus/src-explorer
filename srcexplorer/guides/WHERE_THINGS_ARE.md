# Where things are on each disc

*Vehicles* and *Tracks* list the cars and tracks of an open game by name, and *By kind* lists every file by what it is. This guide is for finding your way in the folders themselves.

Folder names are given as the PlayStation 2 discs spell them. The other consoles write the same names in other capitals, and where a disc is laid out differently, this guide says so.

## Burnout

SRC lists the first game as *Burnout 1*.

| Folder | What is in it |
|---|---|
| *PLAYCARS* | the cars you drive, one folder each, with their engines |
| *TRAFCARS* | traffic: every vehicle in one file on the PlayStation 2 and the GameCube, one file each on the Xbox |
| *TRACKS* | the tracks, one folder each. *REV* holds the same tracks driven the other way |
| *AUDIO/SFX* | the other cars, crashes, and voices |
| *MISC*, *FONTS* | shared textures, menus, and fonts. Xbox and GameCube have the menus in *frontend* |

**Music**: on PlayStation 2, in the folder of each track (*TRACK1.VAG*, *STEREO1.VAG*), with each song in Dolby Digital in *AUDIO/AC3* and the menu music at the top of the disc (*MENU.VAG*). On Xbox and GameCube, in *audio/music*.

**Movies**: *CREDITSN.M2V* and *SPLASHN.M2V*, at the top of the PlayStation 2 disc.

## Burnout 2: Point of Impact

| Folder | What is in it |
|---|---|
| *RACECARS* | cars, one folder each. The *.RCX* file is the car in a race, the *.RCF* file is the car in the menus, and the two *.RWS* files are its engine |
| *TRAFFIC* | every traffic vehicle, in one file |
| *TRACKS/FORWARD*, *TRACKS/REVERSE* | the tracks in each direction, one folder each |
| *AUDIO* | crashes, weather, and what passes by on each track |
| *FRONTEND* | menus, car pictures, and fonts |

**Music**: on PlayStation 2, in the folder of each track (*INTRO.IVS*, *MUSIC.IVS*, *REPLAY.IVS*), with the menus and the credits in *AUDIO*. On GameCube, in *music*. On Xbox, in *music0* and *music1*.

**Xbox** has each track in three places: the road in *tracks0* or *tracks1*, the shared models and textures in *trackpss*, and the lanes and cameras in *tracks*. Open any of them, and SRC puts the track together.

## Burnout 3, Revenge, and Dominator

| Folder | What is in it |
|---|---|
| *PVEH* | cars, by class (see below) |
| *TRACKS* | tracks, by region: *US*, *EU*, and *AS*. In Dominator, *RK* |
| *SOUND* | crashes, boost, menus, and other effects. A car's engine is beside the car, in *PVEH* |
| *OVID* | movies. Dominator has one more in *TVID* |
| *DATA* | textures that every car and track shares, and the game's tables |
| *FE*, *LANGUAGE* | menus, text, and fonts, in Revenge and Dominator. In Burnout 3 they are in *DATA* |

**Music**:

| Game | Where the songs are |
|---|---|
| Burnout 3 and Revenge, PlayStation 2 and Xbox | *TRACKS*, in the two files whose names start with *_EATRAX* |
| Revenge, Xbox 360 | *eatrax*, one file for each song |
| Dominator, PlayStation 2 | *TRACKS*, in *EATRAX0.RWS* and *EATRAX1.RWS* |
| Dominator, PSP | *trax*, one file for each song |

**Car classes** are folders with short names:

| Game | Folders in *PVEH* |
|---|---|
| Burnout 3 and Legends | *COMP* compact, *MSCL* muscle, *CUPE* coupe, *SPRT* sports, *SUPR* super, *HSPC* race special, *HEVY* heavyweight, and *TSPC* traffic |
| Revenge | *HIGH*, *MEDI*, and *LOWR*, each with *AS*, *EU*, and *US* inside, and *TRAF* traffic |
| Dominator | *CLAS* classic, *FACT* factory, *TUNE* tuned, *HROD* hot rod, *SUPR* super, *SPEC* race special, *DOMI* dominator, and *TRAF* traffic |

**A track** is a folder such as *C1_V1*. *V1* and *V2* are the two ways round. It is several files that belong together, and SRC draws the whole track whichever of them you open:

- *STREAMED.DAT*: the world you drive through
- *STATIC.DAT*: textures, collision, and shared models
- *ENVIRO.DAT*: the sky and the light
- *GAMEDATA.BGD*: lanes, checkpoints, the start grid, and traffic
- *PROPINST.DAT*: cones, signs, and other props, in Revenge and Dominator

## Burnout Legends and Dominator on PSP

Everything is under *PSP_GAME/USRDIR*, laid out like Burnout 3. In Legends, *TRACKS* also has *B1* and *B2*, the tracks that come from the first two games. The songs of Legends are in *music*, and those of Dominator in *trax*. The movies in *ovid* have their sound beside them, in a file of the same name.

## Burnout Legends on Nintendo DS

Everything is under *game_data*: *cars*, *enemy* (rivals), *traffic*, *tracks*, *effects*, *overlay* (maps), and *menus*. The music and the sounds are in the files that end in *.dsxe*, such as *music.dsxe*.

## Parts of a disc without a name

Some discs hold data their own file list leaves out. SRC shows it too:

- **GameCube**: *main.dol*, the game's program, and four small system files, at the top of the disc.
- **Nintendo DS**: the *cartridge* folder, with the two programs and the banner.
- **Xbox**: *video partition*, the short film a DVD player shows if someone puts the disc in it.
