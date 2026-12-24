"""srcsdk.core.counts — a number and its noun, in agreement.

    counted(1, "mesh", "meshes")              "1 mesh"
    counted(1234, "triangle")                 "1,234 triangles"
    plural(n, "holds", "hold")                the word a sentence needs

A sentence that has its number does not write "2 item(s)". Where a verb or a
pronoun follows, `plural` picks the rest of the clause as well.

`srcexplorer.words` has the same two for the window, which may not import the
SDK there; its `tests.test_words_agree` holds the two to one answer.
Stdlib-only.
"""

__all__ = ["counted", "plural"]


def plural(n, one, many=None):
    """`one` for exactly 1, else `many` (`one` with an s when not given)."""
    return one if n == 1 else (one + "s" if many is None else many)


def counted(n, one, many=None):
    """`"1 mesh"`, `"0 meshes"`, `"1,234 triangles"`."""
    return "%s %s" % (format(n, ","), plural(n, one, many))
