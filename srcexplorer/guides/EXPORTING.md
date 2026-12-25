# Exporting

The *Export* buttons are under the picture on the page of a car, a track, or a file. *Export JSON* and *Save … as it is* ask for a file name; the others ask for a folder.

An export has the name of its car or its track: *Compact Type 1.glb*, *Silver Lake Northbound.glb*. Several files go in a folder of their own, such as *Compact Type 1 - textures*. Nothing that is already in the folder is replaced: if the name is taken, the new one is *Compact Type 1 (2).glb*. When an export is done, SRC says where it is, and *Open folder* takes you there.

*Stop*, beside the progress of an export, ends it and removes what it had written so far.

| Button | What you get | Opens in |
|---|---|---|
| *Export 3D scene (glTF)…* | one *.glb* file with the models, textures, colors, and transparency, placed as you see them | Blender (*File > Import > glTF 2.0*), Windows 3D Viewer, and most 3D programs |
| *Export mesh (OBJ)…* | an *.obj*, its materials, and a PNG for each texture | almost any 3D program |
| *Export textures…* | a PNG for each picture, in every paint color. With *Advanced* on, the smaller copies the game keeps of each picture come too, in a folder called *mipmaps*. On the page of a track, the pictures of all its files | any picture viewer |
| *Export sound as WAV…* | a WAV for each sound | any player |
| *Export movie as MKV…* | the movie with its sound, in every language it has | VLC and most players |
| *Export streams as they are…* | the movie's picture and sound as separate files, byte for byte | tools for raw video and sound |
| *Export font (.fnt and PNG)…* | the letters as a picture, a list of where each one is, a description (*.srcfont.json*), and TrueType files if you want them | font and game tools |
| *Export JSON…* | what SRC read in the file: names, numbers, and positions | any text editor |
| *Save … as it is…* | the file itself, unchanged | |

A button appears only on files that have something for it to write.

## Which 3D export to choose

Choose glTF. It keeps the transparency, the vertex colors, and the placement of repeated objects, and Blender needs no add-on to open it. OBJ is there for programs that read nothing else: it keeps the textures, the transparency, and the holes in fences and grilles, writes every repeated object out in full, and leaves out the vertex colors.

In Blender, use the *Material Preview* or *Rendered* view to see the textures. The scene uses the paint color chosen in SRC Explorer.

Blender changes colors on their way to the screen. To see a track in the colors of SRC Explorer, open *Render > Color Management* in Blender and set *View Transform* to *Standard*.

The pictures inside a glTF file are made to look right in Blender. Glass, the edge of a leaf, or a wall under a bright lamp can have a picture that differs from the game's own. *Export textures…* writes the game's own pictures.

The light of a track goes out as you see it. A track of *Burnout 3* or a later game is stored dark, so SRC brightens its light when it opens. To export it as dark as the game stores it, turn off *Brighten baked light* under *View options* first.

## Only a part of it

Both 3D exports hold what the view shows. What you take out of it stays out: parts you hid, everything around a part you isolated, and switches you turned off. *Show hidden* and the switches bring it back.

Some switches are off from the start, such as *collision*, *broken props*, and *shadow*. glTF has those layers too, hidden, and in Blender you tick their collections to see them. The sky of a track is hidden there as well: in the game it moves along with the camera. OBJ cannot hide a layer, so they are not in it: turn a switch on first to have its layer in the file. The message at the end says what was left out.

From a file with many vehicles, both exports and *Export textures…* take the vehicles you see. All together, each is an object with its own name, side by side as in the view. One chosen in the list goes out alone, around its own center, and the file has its name: *TRAFFIC (Car taxi).glb*.

The page of any file of a track exports the whole track, as you see it. With *Only this file* on, it exports the file alone. A file of lanes or cameras holds lines and points and no surfaces: Blender shows them while you work and leaves them out of a rendered picture. Choose glTF for these, because Blender opens no points from an OBJ.

## Several files at once

Select files, cars, or tracks in the tree with *Ctrl* or *Shift*. The page then says what is selected and has a button for each export, and a right-click has the same ones. *2 of 5* on a button means that it takes two of them: the sounds between two cars have no model.

They go in a new folder called *SRC export*, each named after its car or its track. Each one is written as its page opens, so a track is whole, and several files of one track are written once.

## Is it the same data?

*Save … as it is…* copies the bytes. Sound is decoded once and never compressed again, and a movie's picture is copied without re-encoding. So a movie keeps its console's format: the player that comes with Windows shows those of the Xbox and the PSP, but not those of the PlayStation 2, which are MPEG-2. VLC plays them all. A PNG holds exactly the pixels the texture decodes to.
