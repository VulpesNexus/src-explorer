"""EXPLORE surface. A reading index with a clear entry path."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QVBoxLayout, QWidget

from ... import surface
from ...adapter import tasks_learning
from ..widgets import button, secondary, text
from ..widgets.basic import separator
from . import home

#: What the button of one kind of guide says; *Open guide* for the rest.
OPEN_LABELS = dict(surface.table("GUIDE_BUTTONS"))
#: Headings inside a long path: ``{path key: {guide number: heading}}``.
CHAPTERS = dict(surface.table("GUIDE_CHAPTERS"))


def _row(doc, shell, ctx, completed, *, featured=False):
    from .. import menus
    row = QWidget()
    row.setObjectName("learningRow")
    row.setProperty("guideFilename", doc.filename)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 12, 0, 12)
    layout.setSpacing(ctx.tokens.spacing.lg)
    if doc.number:
        number = text(str(doc.number), tone="secondary")
        number.setMinimumWidth(28)
        layout.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
    content = QVBoxLayout()
    content.setSpacing(ctx.tokens.spacing.sm)
    title = text(doc.title, type_="subtitle" if featured else "body", wrap=True)
    font = title.font()
    font.setBold(True)
    title.setFont(font)
    content.addWidget(title)
    if doc.promise:
        content.addWidget(secondary(doc.promise))
    action = button(OPEN_LABELS.get(doc.kind, "Open guide"),
                    lambda: shell.open_guide(doc), enabled=doc.exists,
                    reason=doc.promise if doc.exists else menus.GUIDE_ABSENT_TIP % doc.filename,
                    variant="primary" if featured else "", tokens=ctx.tokens, icon_role="learn")
    action.setAccessibleName("Open " + doc.title)
    content.addWidget(action, 0, Qt.AlignmentFlag.AlignLeft)
    layout.addLayout(content, 1)
    read = QCheckBox("Read")
    read.setAccessibleName("Mark read: " + doc.title)
    read.setChecked(doc.filename in completed)
    read.setEnabled(doc.exists)
    read.toggled.connect(lambda value: home._remember(ctx, doc.filename, value))
    layout.addWidget(read, 0, Qt.AlignmentFlag.AlignTop)
    return row


def _collection(collection, shell, ctx, completed):
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(ctx.tokens.spacing.sm)
    layout.addWidget(text(collection.title, type_="title", wrap=True))
    layout.addWidget(secondary(collection.description))
    chapters = CHAPTERS.get(collection.key, {})
    for i, doc in enumerate(collection.documents):
        if doc.number in chapters:
            layout.addSpacing(ctx.tokens.spacing.lg)
            layout.addWidget(text(chapters[doc.number], type_="subtitle", wrap=True))
        if i:
            layout.addWidget(separator())
        layout.addWidget(_row(doc, shell, ctx, completed,
                              featured=collection.key == "start" and i == 0))
    if not collection.documents:
        layout.addWidget(secondary("No guides were found beside this build. Help lists the installed documentation."))
    return body


def populate(page, shell, ctx):
    completed = set(home._completed(ctx.prefs)) if ctx.prefs is not None else set()
    collections = tasks_learning.collections()
    page.tabs.setTabText(0, "Start here")
    # How a guide is read and marked, said once above the rows. The December
    # 7 move from `workspaces.py` dropped this line while its constant and
    # `test_authoring_parity` kept naming it (2026-12-11).
    from .workspaces import LEARN_CAPTION
    page.add(secondary(LEARN_CAPTION))
    page.add(_collection(collections[0], shell, ctx, completed))
    page.gap()
    page.actions_row([
        button("Open a game", shell.choose_game, tokens=ctx.tokens),
        button("Find a vehicle", lambda: shell.activate_workspace("Vehicle"), tokens=ctx.tokens),
        *shell.addon.guide_actions(shell, ctx),
    ])
    for collection in collections[1:]:
        if not collection.documents:
            continue
        page.section(collection.title, _collection(collection, shell, ctx, completed))
        if collection.key == "reference":
            page.tabs.setTabText(page.tabs.count() - 1, "Reference")
