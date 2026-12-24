"""EXPLORE surface. Native sfnt specimen registered only inside this
application process."""
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, QSpinBox
from .basic import secondary


class FontPreview(QWidget):
    def __init__(self, specimen, parent=None):
        super().__init__(parent)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.font_id=QFontDatabase.addApplicationFontFromData(QByteArray(specimen.data))
        if self.font_id < 0:
            layout.addWidget(secondary('Windows could not load this font to show it. Contents lists what is in it.'))
            return
        font_id=self.font_id
        self.destroyed.connect(lambda:QFontDatabase.removeApplicationFont(font_id))
        families=QFontDatabase.applicationFontFamilies(font_id)
        self.family=families[0] if families else specimen.family
        row=QHBoxLayout()
        stored_name=specimen.family or self.family
        original=getattr(specimen,'original_family','')
        display_name='%s (%s)' % (stored_name,original) if original else stored_name
        heading=secondary('%s · %d characters' % (display_name,specimen.glyphs))
        heading.setToolTip(getattr(specimen,'attribution',''))
        heading.setWordWrap(False);row.addWidget(heading)
        row.addStretch(1)
        self.size=QSpinBox();self.size.setRange(8,120);self.size.setValue(32)
        self.size.setSuffix(' pt');self.size.setAccessibleName('Sample size')
        row.addWidget(self.size);layout.addLayout(row)
        self.sample=QTextEdit();self.sample.setAcceptRichText(False)
        self.sample.setObjectName('nativeFontSpecimen')
        self.sample.setAccessibleName('Sample text in this font')
        self.sample.setPlainText('Burnout Revenge\nThe quick brown fox jumps over the lazy dog.\nABCDEFGHIJKLMNOPQRSTUVWXYZ\nabcdefghijklmnopqrstuvwxyz\n0123456789  !? +−= / %')
        self.sample.document().setModified(False)
        layout.addWidget(self.sample,1)
        self.size.valueChanged.connect(self._resize_font);self._resize_font(32)

    def _resize_font(self,size):
        font=QFont(self.family,size)
        self.sample.setFont(font)
        self.sample.document().setDefaultFont(font)
        family=self.family.replace('\\','\\\\').replace('"','\\"')
        # A local rule beats the application's QWidget body-size rule during
        # first polish and future theme changes; setFont alone is overridden.
        self.sample.setStyleSheet('QTextEdit#nativeFontSpecimen { font-family: "%s"; font-size: %dpt; }' % (family,size))

    def set_tokens(self, tokens):
        if hasattr(self,'sample'):
            self._resize_font(self.size.value())
