"""EXPLORE surface. Shared raster viewer: scalable pixels, explicit alpha and
an expandable list."""
from __future__ import annotations
from typing import Callable, Sequence
from PySide6.QtCore import Qt,QEvent,QSize,QRect
from PySide6.QtGui import QImage,QPainter,QColor,QShortcut,QKeySequence
from PySide6.QtWidgets import (QWidget,QLabel,QListWidget,QListWidgetItem,QScrollArea,
                               QSplitter,QVBoxLayout,QCheckBox,QComboBox,QSizePolicy,QToolButton)
from ...view3d.flowlayout import FlowLayout
from .basic import button,caption
from ...theme import DARK,LIGHT
from ...theme.icons import load as load_icon

IMAGE_BOX=256
RASTER_SPLIT=(220,620)


class _RasterCanvas(QLabel):
    def __init__(self,tokens,parent=None):
        super().__init__(parent)
        self.tokens=tokens;self.image=QImage();self.alpha=True;self.checker=True
        self.setAccessibleName('The selected texture')
        self.setProperty('role','preview')

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.fillRect(event.rect(),QColor(self.tokens.surface.sunken))
        if self.image.isNull():
            painter.setPen(QColor(self.tokens.text.secondary))
            painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter|Qt.TextFlag.TextWordWrap,self.text())
            return
        if self.alpha and self.checker:
            # Paint only the exposed rectangle, even when zoomed to a large canvas.
            rect=event.rect();cell=12;surface=self._backdrop()
            for y in range(rect.top()//cell*cell,rect.bottom()+1,cell):
                for x in range(rect.left()//cell*cell,rect.right()+1,cell):
                    color=surface[(x//cell+y//cell)%2]
                    painter.fillRect(QRect(x,y,cell,cell),QColor(color))
        image=self.image if self.alpha else self.image.convertToFormat(QImage.Format.Format_RGB32)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False)
        painter.drawImage(self.rect(),image)

    def _backdrop(self):
        """The surface the checkerboard is made of: the theme's own, or the
        other theme's for a picture that would vanish on it. A font's white
        letters were invisible in the light theme (2026-12-23)."""
        key=(self.image.cacheKey(),self.tokens.name)
        if key!=getattr(self,'_backdrop_for',None):
            small=self.image.scaled(32,32,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
            seen=[small.pixelColor(x,y) for x in range(32) for y in range(32)]
            weight=sum(c.alphaF() for c in seen)
            light=sum(c.lightnessF()*c.alphaF() for c in seen)/weight if weight else .5
            own=QColor(self.tokens.surface.panel).lightnessF()
            hidden=weight<.7*len(seen) and abs(light-own)<.2
            self._backdrop_for=key
            theme=(LIGHT if own<.5 else DARK) if hidden else self.tokens
            # Two surfaces of the light theme are the same white, so the
            # squares take the divider's gray (2026-12-23).
            self._surface=(theme.surface.panel,theme.divider)
        return self._surface


class ImagePreview(QWidget):
    """One image browser used by every codec's image and texture previews."""
    from PySide6.QtCore import Signal
    trackChosen=Signal(str)

    def __init__(self,rows:Sequence,pixels:Callable[[int],tuple],tokens,parent=None,*,advanced=True):
        super().__init__(parent)
        self.tokens=tokens;self._rows=list(rows);self._pixels=pixels;self._advanced=advanced
        self._held=QImage();self._zoom=1.0;self._fit=True
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(160)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(tokens.spacing.sm)
        controls=FlowLayout(spacing=tokens.spacing.sm)
        def zoom_button(role,callback):
            control=QToolButton();control.setProperty('iconRole',role)
            control.setIcon(load_icon(role,16,tokens.text.primary));control.setIconSize(QSize(16,16))
            control.setFixedSize(30,28);control.clicked.connect(callback)
            return control
        self.zoom_out=zoom_button('minus',lambda:self.zoom_by(1/1.25))
        self.zoom_out.setAccessibleName('Zoom image out');self.zoom_out.setToolTip('Zoom out (−)')
        self.zoom_in=zoom_button('plus',lambda:self.zoom_by(1.25))
        self.zoom_in.setAccessibleName('Zoom image in');self.zoom_in.setToolTip('Zoom in (+)')
        self.fit_button=button('Fit',self.fit_image,tokens=tokens)
        self.fit_button.setAccessibleName('Fit image to available space');self.fit_button.setToolTip('Fit image (F)')
        self.actual_button=button('Actual size',self.actual_size,tokens=tokens)
        self.actual_button.setAccessibleName('Show image at actual pixel size');self.actual_button.setToolTip('Actual size (1)')
        self.scale=caption('')
        self.alpha=QCheckBox('Transparency');self.alpha.setChecked(True)
        self.alpha.setAccessibleName('Show image transparency');self.alpha.toggled.connect(self._alpha_changed)
        self.checker=QCheckBox('Checkerboard');self.checker.setChecked(True)
        self.checker.setAccessibleName('Show transparency checkerboard');self.checker.toggled.connect(self._checker_changed)
        self.level=QComboBox();self.level.setAccessibleName('Mipmap level')
        self.level.setToolTip('The smaller copies of this texture that the file stores for distant surfaces.')
        self.level.currentIndexChanged.connect(self._show_level);self.level.hide()
        for widget in (self.zoom_out,self.zoom_in,self.fit_button,self.actual_button,self.scale,self.alpha,self.checker,self.level):controls.addWidget(widget)
        layout.addLayout(controls)
        self.split=QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.list=QListWidget();self.list.setAccessibleName('Textures in this file')
        self.list.setMinimumWidth(130);self.list.setAlternatingRowColors(True)
        self.split.addWidget(self.list)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter);self.scroll.setAccessibleName('The selected texture, scrollable')
        self.picture=_RasterCanvas(tokens);self.scroll.setWidget(self.picture)
        self.scroll.viewport().installEventFilter(self)
        self.split.addWidget(self.scroll);self.split.setStretchFactor(0,0);self.split.setStretchFactor(1,1)
        self.split.setSizes(RASTER_SPLIT);self.split.splitterMoved.connect(self._remember_split)
        layout.addWidget(self.split,1)
        self.note=caption('');self.note.setWordWrap(True);layout.addWidget(self.note)
        # A parentless setVisible(True) briefly exposes an empty native window.
        # Attach the caption before applying its advanced-view visibility.
        self.note.setVisible(advanced)
        self.list.currentRowChanged.connect(self.show_track);self.list.currentRowChanged.connect(self._announce)
        self._shortcuts=[]
        for key,callback in (('+',lambda:self.zoom_by(1.25)),('=',lambda:self.zoom_by(1.25)),('-',lambda:self.zoom_by(1/1.25)),('F',self.fit_image),('1',self.actual_size)):
            shortcut=QShortcut(QKeySequence(key),self);shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback);self._shortcuts.append(shortcut)
        self._fill_list()
        if self._rows:self.list.setCurrentRow(0)
        else:self._update_image()

    def set_tokens(self,tokens):
        """Theme changes repaint existing pixels without resetting view state."""
        self.tokens=tokens;self.picture.tokens=tokens
        self.layout().setSpacing(tokens.spacing.sm)
        self.layout().itemAt(0).layout().setSpacing(tokens.spacing.sm)
        for control,role in ((self.zoom_out,'minus'),(self.zoom_in,'plus')):
            control.setIcon(load_icon(role,16,tokens.text.primary))
        self.picture.update()

    def _remember_split(self,*args):
        global RASTER_SPLIT
        sizes=self.split.sizes()
        if all(sizes):RASTER_SPLIT=tuple(sizes)

    def eventFilter(self,obj,event):
        if obj is self.scroll.viewport() and event.type()==QEvent.Type.Resize and self._fit:
            self._update_image()
        return super().eventFilter(obj,event)

    def _alpha_changed(self,on):
        self.picture.alpha=on;self.checker.setEnabled(on and self.alpha.isEnabled());self.picture.update()

    def _checker_changed(self,on):
        self.picture.checker=on;self.picture.update()

    def zoom_by(self,factor):
        self._fit=False;self._zoom=max(1/32,min(1024,self._zoom*factor));self._update_image()

    def fit_image(self):
        self._fit=True;self._update_image()

    def actual_size(self):
        self._fit=False;self._zoom=1.;self._update_image()

    def _update_image(self):
        have=not self._held.isNull()
        for control in (self.zoom_out,self.zoom_in,self.fit_button,self.actual_button):control.setEnabled(have)
        if not have:
            self.alpha.setEnabled(False);self.checker.setEnabled(False)
            self.picture.resize(max(1,self.scroll.viewport().width()),max(1,self.scroll.viewport().height()))
            self.scale.setText('');self.picture.update();return
        if self._fit:
            size=self.scroll.viewport().size()
            self._zoom=min(max(1,size.width())/self._held.width(),max(1,size.height())/self._held.height())
        width=max(1,round(self._held.width()*self._zoom));height=max(1,round(self._held.height()*self._zoom))
        self.picture.resize(width,height)
        self.scale.setText('%d%%'%round(self._zoom*100))
        self.scale.setAccessibleName('Image zoom %d percent'%round(self._zoom*100))
        self.picture.update()

    def _fill_list(self):
        self.list.clear()
        for row in self._rows:
            title=getattr(row,'title','') or row.label
            item=QListWidgetItem('%s — %d×%d'%(title,row.width,row.height));item.setToolTip(row.note if row.note and self._advanced else title)
            if not row.viewable:item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEnabled)
            self.list.addItem(item)

    def show_track(self,index):
        if not 0<=index<len(self._rows):return
        row=self._rows[index];levels=((row.width,row.height),)+tuple(getattr(row,'levels',()) or ())
        self.level.blockSignals(True);self.level.clear()
        for at,(width,height) in enumerate(levels):self.level.addItem('%s%d×%d'%('Full size, ' if not at else 'Level %d, '%at,width,height))
        self.level.blockSignals(False);self.level.setVisible(len(levels)>1)
        self._show(row,self._pixels(index))
        self.note.setText((row.note or '') if self._advanced else '')

    def _show_level(self,level):
        index=self.list.currentRow()
        if level>=0 and 0<=index<len(self._rows):
            self._show(self._rows[index],self._pixels(index,level) if level else self._pixels(index))

    def _show(self,row,pixels):
        width,height,rgba=pixels
        if width and height and rgba:
            self._held=QImage(rgba,width,height,width*4,QImage.Format.Format_RGBA8888).copy()
            self.picture.image=self._held;self.picture.setText('')
            has_alpha=rgba[3::4].count(255)!=len(rgba)//4
            self.alpha.setEnabled(has_alpha);self.checker.setEnabled(has_alpha and self.alpha.isChecked())
        else:
            self._held=QImage();self.picture.image=QImage()
            self.picture.setText('This texture has no pixels this build can decode.')
            self.alpha.setEnabled(False);self.checker.setEnabled(False)
        self._update_image()

    def _announce(self,index):
        if 0<=index<len(self._rows):self.trackChosen.emit(self._rows[index].label)

    def select_label(self,label):
        for index,row in enumerate(self._rows):
            if row.label==label:
                if self.list.currentRow()!=index:self.list.setCurrentRow(index)
                return True
        return False

    def pixels_for_label(self,label):
        for index,row in enumerate(self._rows):
            if row.label==label and row.viewable:return self._pixels(index)
        return 0,0,b''

    def set_rows(self,rows,pixels=None):
        current=self.list.currentRow();wanted=self._rows[current].label if 0<=current<len(self._rows) else ''
        self._rows=list(rows)
        if pixels is not None:self._pixels=pixels
        self.list.blockSignals(True);self._fill_list();self.list.blockSignals(False)
        if self._rows:
            index=next((i for i,r in enumerate(self._rows) if r.label==wanted),0)
            self.list.setCurrentRow(index);self.show_track(index)
        else:
            self._held=QImage();self.picture.image=QImage();self.picture.setText('No image tracks.');self._update_image()
