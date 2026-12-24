"""EXPLORE surface. Read-only module work surface: recorded sections, symbols
and raw bytes."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QTabWidget,QComboBox,QSizePolicy
from shiboken6 import isValid
from .basic import secondary
from .datatable import simple_table
from .hexview import HexView
from ...adapter import tasks_executable_view as service


class ExecutablePreview(QWidget):
    def __init__(self,ctx,asset=None,opened=None,parent=None):
        super().__init__(parent)
        self.ctx=ctx;self.snapshot=None
        self.layout_=QVBoxLayout(self);self.layout_.setContentsMargins(0,8,0,0)
        self.layout_.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.status=secondary('Reading the program…')
        self.status.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        self.status.setWordWrap(True);self.layout_.addWidget(self.status)
        if ctx.bridge is None:
            self.status.setText('This window cannot read it. Its bytes are under Technical details.')
            return
        def done(result):
            if isValid(self):self._loaded(result)
        def failed(exc):
            if isValid(self):self.status.setText('SRC could not read this program: %s' % exc)
        task=ctx.bridge.run(lambda _:service.describe(asset,opened),name='Inspect executable module',
                             key='module-preview',on_done=done,on_error=failed,cancellable=True)
        if task is not None:self.destroyed.connect(lambda:task.cancel())

    def _loaded(self,result):
        if result is None:
            self.status.setText('SRC does not know this kind of program.')
            return
        self.snapshot=result;self.status.setText(result.note)
        self.tabs=QTabWidget();self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setAccessibleName('Parts of this program')
        self.layout_.addWidget(self.tabs,1)
        sections=QWidget();layout=QVBoxLayout(sections);layout.setContentsMargins(0,8,0,0)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(secondary(' · '.join('%s: %s' % pair for pair in result.fields)))
        rows=[(name,'0x%08X'%addr,'0x%X'%off,size,'0x%X'%flags,type_)
              for name,addr,off,size,flags,type_ in result.sections]
        self.section_table=simple_table(('Section','Address','File offset','Bytes','Flags','Type'),rows,
                        self.ctx.tokens,filterable=True,stretch_column=0,mono=(1,2),max_height=600)
        self.section_table.set_expandable(True);layout.addWidget(self.section_table,1)
        self.tabs.addTab(sections,'Sections')
        symbols=[(name,'0x%08X'%addr,size,type_,bind,shndx)
                 for name,addr,size,type_,bind,shndx in result.symbols]
        self.symbol_table=simple_table(('Name','Address','Bytes','Type','Binding','Section'),symbols,
                        self.ctx.tokens,filterable=True,stretch_column=0,mono=(1,),max_height=600,
                        empty='This program kept no names.')
        self.symbol_table.layout().setContentsMargins(0,8,0,0)
        self.symbol_table.set_expandable(True);self.tabs.addTab(self.symbol_table,'Names (%d)'%result.symbol_count)
        raw=QWidget();raw_layout=QVBoxLayout(raw);raw_layout.setContentsMargins(0,0,0,0)
        self.section_choice=QComboBox();self.section_choice.setAccessibleName('Section to show')
        for i,row in enumerate(result.sections):self.section_choice.addItem(row[0] or '(unnamed section %d)'%i,i)
        raw_layout.addWidget(self.section_choice)
        # The whole file; choosing a section moves to it. It was the first
        # 4,096 bytes of the section and nothing else until 2026-12-23.
        data=result.data
        self.bytes=HexView(self.ctx.tokens,lambda offset,length:data[offset:offset+length],
                           len(data),outline=False)
        self.bytes.setAccessibleName('Bytes of the program')
        self.bytes.text.setMaximumHeight(16777215)
        self.bytes.layout().setStretch(self.bytes.layout().indexOf(self.bytes.body),1)
        raw_layout.addWidget(self.bytes,1)
        self.tabs.addTab(raw,'Bytes')
        self.section_choice.currentIndexChanged.connect(self._show_bytes)
        self.section_table.on_row_activated(lambda i:self.section_choice.setCurrentIndex(i))
        self._show_bytes(0)

    def _show_bytes(self,index):
        if index<0 or self.snapshot is None:return
        name,_addr,start,size,_flags,type_=self.snapshot.sections[index]
        if type_==8 or not size:
            self.bytes.show_span(None,None)
            self.bytes.note.setText('%s has no bytes in the file.'%(name or 'This section'))
            return
        self.bytes.show_span(start,size,name)
