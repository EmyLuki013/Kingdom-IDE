from PySide6.QtWidgets import QTabWidget, QTabBar, QMenu, QApplication
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent, QContextMenuEvent
import os


class CloseButtonTabBar(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMovable(True)
        self.setTabsClosable(True)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.MiddleButton:
            i = self.tabAt(event.position().toPoint())
            if i >= 0:
                self.tabCloseRequested.emit(i)
                event.accept()
                return
        super().mouseReleaseEvent(event)


class TabWidget(QTabWidget):
    tab_content_modified = Signal(int, bool)
    tab_close_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.setTabBar(CloseButtonTabBar())
        self.setDocumentMode(True)
        self.tabBar().tabCloseRequested.connect(self.tab_close_requested.emit)

    def add_tab(self, widget, filename):
        index = self.addTab(widget, self.get_display_name(filename))
        self.setTabToolTip(index, filename or "")
        return index

    def get_display_name(self, filename):
        return os.path.basename(filename) if filename else "Sem título"

    def set_tab_modified(self, index, modified):
        if index < 0:
            return
        text = self.tabText(index)
        if modified and not text.endswith(" *"):
            self.setTabText(index, text + " *")
        elif not modified and text.endswith(" *"):
            self.setTabText(index, text[:-2])

    def set_tab_filename(self, index, filename):
        modified = self.tabText(index).endswith(" *")
        self.setTabText(index, self.get_display_name(filename) + (" *" if modified else ""))
        self.setTabToolTip(index, filename or "")

    def contextMenuEvent(self, event: QContextMenuEvent):
        i = self.tabBar().tabAt(self.tabBar().mapFromGlobal(event.globalPos()))
        if i < 0:
            return
        menu = QMenu(self)
        a_close = menu.addAction("Fechar")
        a_others = menu.addAction("Fechar Outros")
        a_all = menu.addAction("Fechar Todos")
        menu.addSeparator()
        a_copy = menu.addAction("Copiar Caminho")
        a_copy.setEnabled(bool(self.tabToolTip(i)))
        act = menu.exec(event.globalPos())
        if act == a_close:
            self.tab_close_requested.emit(i)
        elif act == a_others:
            self.close_other_tabs(i)
        elif act == a_all:
            self.close_all_tabs()
        elif act == a_copy:
            QApplication.clipboard().setText(self.tabToolTip(i))

    def _close_widgets(self, widgets):
        for w in widgets:
            i = self.indexOf(w)
            if i >= 0:
                self.tab_close_requested.emit(i)

    def close_other_tabs(self, keep_index):
        keep = self.widget(keep_index)
        self._close_widgets([self.widget(i) for i in range(self.count()) if self.widget(i) is not keep])

    def close_all_tabs(self):
        self._close_widgets([self.widget(i) for i in range(self.count())])
