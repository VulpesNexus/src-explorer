"""srcsdk.tools.soundcarry — carry a sound's name from the disc that has it.

    python -m srcsdk.tools.soundcarry CORPUS --check --json 1.json
    python -m srcsdk.tools.soundcarry CORPUS --carry --json 2.json
    python -m srcsdk.tools.soundcarry CORPUS --movies --json 3.json
    python -m srcsdk.tools.soundcarry --write 1.json 2.json 3.json

The last one makes the table that ships, `knowledge/sound_names.json`. It holds
names, numbers, and digests, and never a sample. The parts take an hour or two
each and can run at once; `--only` limits the first two to some files.

**What needs it.** The Xbox discs of Burnout 3 keep the commentator and the
movies' sound in XACT wave banks, and those have no names. The PS2 discs hold
the same recordings in RenderWare streams that name every one: `--carry` finds,
for each unnamed wave, the PS2 recording with the same content.

`--movies` gives the numbered sounds of Burnout Revenge the movie that plays
them (`tools.moviesound`, which reads the game's own choice), and the songs of
the second Xbox bank of EA Trax their numbers. No title is written: titles are
read from the player's disc (`tools.audionames`).

**A match is by content.** Each sound becomes three short series, one value
per 10 ms: how loud it is, how loud its changes from sample to sample are, and
the ratio of the two, which follows the pitch and the hiss. None depends on
the codec, the volume, or the sample rate much. Two sounds match when

* their lengths differ by at most `LENGTH_SLACK`, and
* their series move together: `score` is the lower of the correlations of the
  first two, at the best shift of up to 30 ms (an encoder's delay).

`MATCH` is what a score has to reach, and the best candidate has to beat every
**other recording** by `MARGIN`; otherwise the sound stays unnamed. Two names
for the same samples are one recording, and the sound is shown with both.
Position in the bank is never used to decide, which makes it a check: 1,637 of
the 1,639 names carried on 2026-12-23 stand where the PS2 file has them. The
other two are in one Spanish bank (`EU/P1_V1/S_DJRACE`), which has two other
lines there, by their lengths as well.

**The error rate is measured, not assumed** (`--check`). Banks that have their
own names on both consoles are matched blind, every sound against every sound
of the title on the other console, and the carried name is compared with the
bank's own. The counts are in the table under `checked`.

Stdlib-only. Reads the corpus, writes only the table.
"""
import argparse
import array
import hashlib
import json
import math
import os
import re
import sys

from ..core import wavename

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(os.path.dirname(HERE), "knowledge", "sound_names.json")

HOP = 0.01                      # seconds per value of a series
LENGTH_SLACK = 0.06             # seconds
SHIFT = 3                       # values either way
#: The rule, chosen on 2026-12-23 from the scores of `--check` and committed
#: before any name was carried by it:
#:
#: * With the right recording taken away, nothing scores 0.95 among the 4,051
#:   recordings `carry` can use. The commentator's lines stay below 0.76 (only
#:   695 of 3,882 have another line of their length at all); the highest are a
#:   crash and its slow version, 0.943, and the menu music of two car classes,
#:   0.941.
#: * Burnout 3 and Revenge effects, Xbox against PS2: with a lead of 0.05, no
#:   wrong name and 1,856 right ones. With 0.03, one wrong: some short sounds
#:   are that alike.
#: * On the PSP, 0 wrong for Legends and 4 for Dominator, whose disc has the
#:   same recording under another name (its `woodenbxht` is the PS2's
#:   `woodensign`). No name is carried to a PSP bank: those have their own.
MATCH = 0.97
MARGIN = 0.05

#: How much of a file the digest that finds it covers. The first 64 KiB hold
#: every directory these formats have, and the size is part of the key.
KEY_BYTES = 1 << 16


def key_of(blob, size=None):
    """The key of a sound file in the table: its size and how it begins."""
    size = len(blob) if size is None else size
    h = hashlib.sha256(b"%d:" % size)
    h.update(bytes(blob[:KEY_BYTES]))
    return h.hexdigest()[:24]


def _key(path):
    """`key_of` a file on disk, reading only what the key needs."""
    with open(path, "rb") as fh:
        return key_of(fh.read(KEY_BYTES), os.path.getsize(path))


class Progress(object):
    """The results so far, in a JSON file that is written after every step: a
    run that is stopped goes on where it was."""

    def __init__(self, path=""):
        self.path, self.done = path, {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.done = json.load(fh)

    def part(self, name):
        return self.done.setdefault(name, {})

    def save(self):
        if not self.path:
            return
        with open(self.path + ".new", "w", encoding="utf-8",
                  newline="\n") as fh:
            json.dump(self.done, fh, ensure_ascii=False)
        os.replace(self.path + ".new", self.path)


# ------------------------------------------------------------ one sound ----
class Print(object):
    """A sound's fingerprint, with every name the recording goes by."""

    __slots__ = ("names", "where", "seconds", "loud", "edge", "digest")

    def __init__(self, wave, name="", where=""):
        self.names, self.where = (name,) if name else (), where
        rate, step = wave.sample_rate, wave.channels
        # One channel, and of a long sound one sample in four: 80 values
        # stand for 10 ms well enough, and an hour of speech stays an hour.
        data = wave.samples
        if not isinstance(data, array.array):
            data = array.array("h", data)
        self.digest = hashlib.sha1(memoryview(data)).digest()
        self.seconds = len(data) / float(step) / rate
        if self.seconds > 8:
            step *= 4
            rate /= 4.0
        mono = data[::step]
        hop = rate * HOP
        self.loud, self.edge = array.array("f"), array.array("f")
        for k in range(int(len(mono) / hop)):
            part = mono[int(k * hop):int((k + 1) * hop)]
            level = sum(map(abs, part)) / float(len(part))
            change = sum(map(abs, map(int.__sub__, part[1:], part))) \
                / float(max(1, len(part) - 1))
            self.loud.append(20 * math.log10(level + 1.0))
            self.edge.append(20 * math.log10(change + 1.0))


def _correlation(a, b):
    n = len(a)
    if n < 4:
        return 0.0
    ma, mb = sum(a) / n, sum(b) / n
    ab = aa = bb = 0.0
    for x, y in zip(a, b):
        x -= ma
        y -= mb
        ab += x * y
        aa += x * x
        bb += y * y
    if aa < 1e-6 * n or bb < 1e-6 * n:
        return 0.0
    return ab / math.sqrt(aa * bb)


def score(a, b):
    """How alike two prints are, -1 to 1; -1 when the lengths rule it out."""
    if abs(a.seconds - b.seconds) > LENGTH_SLACK:
        return -1.0
    best = -1.0
    for shift in range(-SHIFT, SHIFT + 1):
        i, j = max(0, shift), max(0, -shift)
        n = min(len(a.loud) - i, len(b.loud) - j)
        if n < 4:
            continue
        got = min(_correlation(a.loud[i:i + n], b.loud[j:j + n]),
                  _correlation(a.edge[i:i + n], b.edge[j:j + n]))
        best = max(best, got)
    return best


def recordings(prints):
    """One print per recording. Sounds with the same samples are one, whatever
    they are called, and it keeps all their names: a PS2 disc has some of the
    commentator's lines twice, as `dj_ca1_01` and `dj_zzc_01`, and nothing in
    the sound says which of the two another disc means."""
    kept = {}
    for p in prints:
        if p is None or not p.names:
            continue
        held = kept.setdefault((p.digest, p.seconds), p)
        if held is not p:
            known = {n.casefold() for n in held.names}
            held.names += tuple(n for n in p.names
                                if n.casefold() not in known)
    return list(kept.values())


def nearest(target, sources):
    """`(recording, score, score of the nearest that shares no name with it)`,
    whatever the scores are; `(None, -1, -1)` when none has the length."""
    ranked = sorted(((score(target, s), s) for s in sources),
                    key=lambda x: -x[0])
    ranked = [r for r in ranked if r[0] > -1.0]
    if not ranked:
        return None, -1.0, -1.0
    top, source = ranked[0]
    own = {n.casefold() for n in source.names}
    other = next((v for v, s in ranked if own.isdisjoint(
        n.casefold() for n in s.names)), -1.0)
    return source, top, other


def accepted(top, other):
    """The rule a name is carried by."""
    return top >= MATCH and top - other >= MARGIN


def match(target, sources):
    """`nearest`, with no source when the rule does not accept it."""
    source, top, other = nearest(target, sources)
    return source if accepted(top, other) else None, top, other


# ---------------------------------------------------------- the corpus -----
def _files(corpus, build, pattern):
    """`(path inside the build, full path)` of a build's matching files."""
    root = os.path.join(corpus, build)
    out = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "$"))
                         and not os.path.isjunction(os.path.join(folder, d)))
        for name in sorted(names):
            full = os.path.join(folder, name)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if re.fullmatch(pattern, rel, re.I):
                out.append((rel, full))
    return out


def _builds(corpus, title, console):
    """The builds of a title on a console, retail first: a retail disc is the
    better witness of a name that a prototype also has."""
    out = [b for b in os.listdir(corpus) if b.startswith(title + " (")
           and b.endswith("(%s)" % console)]
    return sorted(out, key=lambda b: ("(Retail)" not in b, b))


def _tracks(full):
    from ..core import preview
    from .openasset import OpenAsset
    asset = OpenAsset(full)
    return (asset.previews or {}).get(preview.AUDIO) or [], asset


class _Sound(object):
    """One sound of a large bank: its name, and its samples when asked."""

    def __init__(self, name, load):
        self.name, self.load, self.playable = name, load, True

    def decode_waveform(self, cache=False):
        return self.load()


#: A stream larger than this is read a sound at a time. The page's reader
#: holds the whole file, which for 187 MB of songs is more than a run beside
#: other work should take.
_LARGE = 16 << 20


def _sounds(full):
    """The sounds of a file, for reading one after another."""
    if os.path.getsize(full) > _LARGE and full.lower().endswith(".rws"):
        from . import moviesound
        place, leaf = moviesound._Place(full), os.path.basename(full)
        bank, samples = moviesound._rws_bank(place, leaf)
        samples.close()
        return [_Sound(segment.name or "",
                       moviesound._rws_segment(place, leaf, i))
                for i, segment in enumerate(bank.stream_format.segments)]
    return _tracks(full)[0]


def _prints(full, where):
    """The prints of one file's sounds, None for one that does not decode."""
    out = []
    for track in _sounds(full):
        wave = track.decode_waveform(cache=False) if track.playable else None
        out.append(Print(wave, track.name, where)
                   if wave is not None and wave.frames else None)
        del wave
    return out


#: The banks with no names, and where the same recordings have them:
#: `(title, Xbox pattern)`; the PS2 file is the one of the same name.
UNNAMED = (("Burnout 3", r"tracks/(?!_eatrax).*\.xwb|ovid/movie\.xwb"),)

#: Banks named on both sides, for `--check`: `(label, title and console of the
#: sounds to name, pattern, title and console of the source, pattern)`.
KNOWN = (
    ("Burnout 3 effects, Xbox from PS2",
     ("Burnout 3", "Xbox"), r"(sound|tracks)/.*\.awd|pveh/.*\.[hl]wd",
     ("Burnout 3", "PS2"), r"(sound|tracks)/.*\.awd|pveh/.*\.[hl]wd"),
    ("Burnout Revenge effects, Xbox from PS2",
     ("Burnout Revenge", "Xbox"), r"(sound|tracks)/.*\.awd",
     ("Burnout Revenge", "PS2"), r"(sound|tracks)/.*\.awd"),
    ("Burnout Legends effects, PSP from Burnout 3 PS2",
     ("Burnout Legends", "PSP"), r".*(sound|tracks|pveh)/.*\.[shl]dt",
     ("Burnout 3", "PS2"), r"(sound|tracks)/.*\.awd|pveh/.*\.[hl]wd"),
    ("Burnout Dominator effects, PSP from PS2",
     ("Burnout Dominator", "PSP"), r".*(sound|tracks|pveh)/.*\.[shl]dt",
     ("Burnout Dominator", "PS2"), r"(sound|tracks)/.*\.awd|pveh/.*\.[hl]wd"),
)


def _same(one, other):
    """Do two consoles mean one sound by these names? The PSP drops the
    variant; where both have it, it has to agree."""
    a, b = wavename.split(one), wavename.split(other)
    if a and b:
        return one.casefold() == other.casefold()

    def stem(name):
        got = wavename.split(name)
        name = got[0] if got else re.sub(r", \d+ of \d+$", "", name)
        return wavename.plain(name).casefold()

    return stem(one) == stem(other)


def _pool(corpus, title, console, pattern):
    """Every distinct sound with a name in the matching banks of one title on
    one console, a file at a time."""
    seen = set()
    for build in _builds(corpus, title, console):
        for rel, full in _files(corpus, build, pattern):
            key = _key(full)
            if key not in seen:
                seen.add(key)
                yield key, "%s/%s" % (build, rel), full


def check(corpus, only="", say=print, progress=None):
    """Match banks whose names are known on both sides, blind, and keep every
    score: `{label: {file: [[name, names found, is it one of them?, score,
    score of the nearest other recording, is the name there at all?]]}}`. No
    rule is applied, so the rule can be chosen from this."""
    progress = progress or Progress()
    for label, wanted, want_pattern, source, source_pattern in KNOWN:
        if only and only not in label:
            continue
        done = progress.part("checked").setdefault(label, {})
        todo = [t for t in _pool(corpus, wanted[0], wanted[1], want_pattern)
                if t[0] not in done]
        if not todo:
            continue
        sources = []
        for _key_, where, full in _pool(corpus, source[0], source[1],
                                        source_pattern):
            sources = recordings(sources + _prints(full, where))
            _rest()
        for key, where, full in todo:
            rows = []
            for t in _prints(full, where):
                if t is None or not t.names:
                    continue
                found, top, other = nearest(t, sources)
                rows.append(_row(t.names[0], found, top, other, any(
                    _same(n, t.names[0]) for s in sources for n in s.names)))
            done[key] = rows
            progress.save()
            _rest()
        say("%s: %d files, %d sounds" % (label, len(done),
                                         sum(map(len, done.values()))))
    return progress.done.get("checked", {})


def _row(name, found, top, other, there):
    names = list(found.names) if found else []
    return [name, names, any(_same(n, name) for n in names), round(top, 4),
            round(other, 4), there]


def check_speech(corpus, say=print, progress=None):
    """What a recording is taken for when the right one is not there: every
    PS2 recording that `carry` could use, against the others of its own file
    on every PS2 disc, without the ones that share a name with it. Whatever
    the rule accepts here is a wrong name. Same rows as `check`."""
    progress = progress or Progress()
    done = progress.part("checked").setdefault(ABSENT, {})
    pools = {}
    for title, pattern in UNNAMED:
        for key, where, full in _pool(corpus, title, "PS2", pattern.replace(
                r"\.xwb", r"\.rws")):
            pools.setdefault(_parent(where.split("/", 1)[1]), []).append(
                (key, where, full))
    for folder, files in sorted(pools.items()):
        if folder in done:
            continue
        held = recordings([p for _k, where, full in files
                           for p in _prints(full, where)])
        rows = []
        for one in held:
            own = {n.casefold() for n in one.names}
            found, top, other = nearest(one, [
                s for s in held if own.isdisjoint(
                    n.casefold() for n in s.names)])
            rows.append(_row(one.names[0], found, top, other, False))
        done[folder] = rows
        progress.save()
        _rest()
    say("%s: %d files, %d recordings" % (ABSENT, len(done),
                                         sum(map(len, done.values()))))
    return done


#: The label of `check_speech`.
ABSENT = "Burnout 3 commentator and movies, the right line taken away"


def judge(rows, rule=accepted):
    """`(right, right among several names, wrong, refused, not there)` of
    `check` rows by a rule. A sound that is not on the other console and is
    given a name is wrong."""
    right = several = wrong = refused = absent = 0
    for _name, names, same, top, other, there in rows:
        if rule(top, other):
            if not same:
                wrong += 1
            elif len(names) > 1:
                several += 1
            else:
                right += 1
        elif there:
            refused += 1
        else:
            absent += 1
    return right, several, wrong, refused, absent


def _rest():
    """A place where a long run may be held up (a hook for whoever runs it)."""
    import builtins
    getattr(builtins, "light_rest", lambda: None)()


# ------------------------------------------------------------ the table ----
def _parent(rel):
    return rel.rsplit(".", 1)[0].casefold()


def carry(corpus, only="", say=print, progress=None):
    """`{key: {"file", "from", "names", "scores"}}` of every unnamed bank."""
    progress = progress or Progress()
    out = progress.part("carried")
    for title, pattern in UNNAMED:
        donors = {}
        for build in _builds(corpus, title, "PS2"):
            for rel, full in _files(corpus, build, pattern.replace(
                    r"\.xwb", r"\.rws")):
                donors.setdefault(_parent(rel), []).append((build, rel, full))
        cache = {}

        def prints(build, rel, full):
            digest = _key(full)
            if digest not in cache:
                cache[digest] = _prints(full, "%s/%s" % (build, rel))
            return cache[digest]

        for build in _builds(corpus, title, "Xbox"):
            for rel, full in _files(corpus, build, pattern):
                if only and only.casefold() not in rel.casefold():
                    continue
                key = _key(full)
                if key in out:
                    continue
                _rest()
                targets = _prints(full, rel)
                sources = recordings([p for d in donors.get(_parent(rel), ())
                                      for p in prints(*d)])
                names, where, scores = [], {}, []
                for i, t in enumerate(targets):
                    found, top, _other = match(t, sources) if t else (
                        None, -1.0, -1.0)
                    names.append(" or ".join(found.names) if found else "")
                    scores.append(round(top, 3))
                    if found:
                        where[found.where] = where.get(found.where, 0) + 1
                out[key] = {"file": rel.lower(), "names": names,
                            "from": sorted(where, key=lambda w: -where[w]),
                            "scores": scores}
                progress.save()
                cache_note = "" if all(names) else "  unnamed: %s" % [
                    (i, scores[i]) for i, n in enumerate(names) if not n]
                say("%s %s: %d of %d named, lowest score %.3f%s" % (
                    build, rel, sum(map(bool, names)), len(names),
                    min(s for s, n in zip(scores, names) if n)
                    if any(names) else 0, cache_note))
        cache.clear()
    return out


# -------------------------------------------------------------- the songs --
def song_numbers(corpus, say=print, progress=None):
    """The game's number of each song of a second Xbox bank, the one song file
    that does not say it: the first bank's are counted, in the first bank."""
    from . import audionames
    progress = progress or Progress()
    out = progress.part("songs")
    for title in ("Burnout 3", "Burnout Revenge"):
        for build in _builds(corpus, title, "Xbox"):
            for rel, full in _files(corpus, build, r"tracks/_eatrax1\.xwb"):
                count = len(_tracks(full)[0])
                out[_key(full)] = {
                    "file": rel.lower(),
                    "songs": audionames.numbers(full, [None] * count)}
                progress.save()
    say("%d second banks of songs" % len(out))
    return out


# ------------------------------------------------------------- the movies --
def movies(corpus, only="", say=print, progress=None):
    """The movie that plays each sound of a bank that does not name them: the
    numbered ones of Burnout Revenge, and Burnout 3's on the Xbox. Read from
    the game's own choice, not matched."""
    from . import moviesound
    progress = progress or Progress()
    out = progress.part("movies")
    for title, console, bank in (
            ("Burnout Revenge", "PS2", r"tracks/movies\.rws"),
            ("Burnout Revenge", "Xbox", r"tracks/movies\.xwb"),
            ("Burnout 3", "Xbox", r"ovid/movie\.xwb")):
        for build in _builds(corpus, title, console):
            for rel, full in _files(corpus, build, bank):
                key = _key(full)
                kept = out.setdefault(key, {"file": rel.lower(), "names": {},
                                            "builds": []})
                if build in kept["builds"]:
                    continue
                _rest()
                names = {int(n): set(v) for n, v in kept["names"].items()}
                for movie, path in _files(corpus, build,
                                          r"ovid/.*\.(m2v|xmv)"):
                    stem = movie.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                    stem = re.sub(r"_[NP]$", "", stem, flags=re.I)
                    for sound in moviesound.answer(path).sounds:
                        m = re.search(r"(?:segment|wave) (\d+)", sound.origin)
                        if m:
                            names.setdefault(int(m.group(1)) - 1,
                                             set()).add(stem.upper())
                kept["names"] = {str(n): sorted(v)
                                 for n, v in sorted(names.items())}
                kept["builds"].append(build)
                progress.save()
                say("%s %s: %d sounds with a movie" % (build, rel,
                                                       len(names)))
    return out


# --------------------------------------------------------------- the table --
ABOUT = ("Names of sounds whose own file does not say them, by the size and "
         "the first 64 KiB of the file (tools.soundcarry.key_of): `names` of "
         "the same recordings on another disc, `movies` that play a sound, "
         "and `songs` by their numbers. Made by python -m "
         "srcsdk.tools.soundcarry; never edited by hand.")
BY_RECORDING = ("Named by comparison with the same recording on PlayStation 2, "
                "where it is called %s.")
BY_MOVIE = "The game plays it with the movie %s."


def _some(names):
    """Up to three movies by name; ten share one sound in places."""
    return ", ".join(names) if len(names) <= 3 else \
        "%s, %s, and %d more" % (names[0], names[1], len(names) - 2)


def write(parts, say=print):
    """`knowledge/sound_names.json` from the results of the other commands."""
    table = {"about": ABOUT, "checked": [], "banks": {}}

    def put(key, bank, what, values):
        table["banks"].setdefault(key, {"file": bank["file"]})[what] = values

    for path in parts:
        with open(path, encoding="utf-8") as fh:
            part = json.load(fh)
        for label, files in part.get("checked", {}).items():
            found = [r for rows in files.values() for r in rows]
            table["checked"].append(dict(zip(
                ("banks", "sounds", "right", "several", "wrong", "refused",
                 "elsewhere"),
                (label, len(found)) + judge(found))))
        for key, bank in part.get("carried", {}).items():
            if any(bank["names"]):
                put(key, bank, "names", bank["names"])
        for key, bank in part.get("movies", {}).items():
            if bank["names"]:
                put(key, bank, "movies", [
                    _some(bank["names"].get(str(i), ()))
                    for i in range(1 + max(map(int, bank["names"])))])
        for key, bank in part.get("songs", {}).items():
            put(key, bank, "songs", bank["songs"])
    table["checked"].sort(key=lambda r: r["banks"])
    table["banks"] = dict(sorted(table["banks"].items(),
                                 key=lambda b: (b[1]["file"], b[0])))
    with open(TABLE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(table, fh, ensure_ascii=False, indent=0,
                  separators=(",", ":"))
        fh.write("\n")
    say("%s: %d banks" % (TABLE, len(table["banks"])))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("corpus", nargs="?")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--carry", action="store_true",
                        help="match the unnamed banks and print the result")
    parser.add_argument("--movies", action="store_true",
                        help="the movie of each sound of Burnout Revenge, "
                        "and the numbers of the songs")
    parser.add_argument("--write", nargs="+", metavar="JSON", default=(),
                        help="make the table from the parts")
    parser.add_argument("--only", default="", help="part of a label or path")
    parser.add_argument("--json", default="", help="the results, written "
                        "after every file; a stopped run goes on from it")
    args = parser.parse_args(argv)
    if args.write:
        write(args.write)
        return 0
    if not args.corpus:
        parser.error("the folder that holds the builds is missing")
    progress = Progress(args.json)
    if args.movies:
        movies(args.corpus, args.only, progress=progress)
        song_numbers(args.corpus, progress=progress)
    if args.check:
        check(args.corpus, args.only, progress=progress)
        if not args.only:
            check_speech(args.corpus, progress=progress)
    if args.carry:
        carry(args.corpus, args.only, progress=progress)
    progress.save()
    return 0


if __name__ == "__main__":
    sys.exit(main())
