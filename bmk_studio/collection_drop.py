import json
from PySide6.QtCore import Qt,Signal
from PySide6.QtWidgets import QListWidget

MIME='application/x-bmk-library-references'

class CollectionDropList(QListWidget):
    referencesDropped=Signal(str,object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMaximumHeight(150)
        self.setProperty('dropTarget',True)
        self.setProperty('dropActive',False)
        self.setToolTip('선택한 이미지 카드를 컬렉션 이름 위로 드래그 · 원본 파일은 이동하지 않습니다')

    def _set_drop_active(self,active:bool):
        if bool(self.property('dropActive'))==bool(active):
            return
        self.setProperty('dropActive',bool(active))
        style=self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def dragEnterEvent(self,event):
        if event.mimeData().hasFormat(MIME):
            self._set_drop_active(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if event.mimeData().hasFormat(MIME) and item is not None:
            self._set_drop_active(True)
            self.setCurrentItem(item)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self,event):
        self._set_drop_active(False)
        self.clearSelection()
        super().dragLeaveEvent(event)

    def dropEvent(self,event):
        self._set_drop_active(False)
        item=self.itemAt(event.position().toPoint())
        if not item or not event.mimeData().hasFormat(MIME):event.ignore();return
        try:paths=json.loads(bytes(event.mimeData().data(MIME)))
        except (ValueError,TypeError):event.ignore();return
        if not isinstance(paths,list) or not all(isinstance(path,str) for path in paths):event.ignore();return
        self.referencesDropped.emit(item.text(),paths);event.setDropAction(Qt.DropAction.CopyAction);event.accept()
