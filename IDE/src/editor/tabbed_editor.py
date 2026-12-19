from PySide6.QtWidgets import QWidget, QVBoxLayout, QMessageBox
from PySide6.QtCore import Signal
import os

from .tab_widget import TabWidget
from .multi_language_editor import MultiLanguageEditor, FILE_FILTERS


class TabbedEditor(QWidget):
    file_opened = Signal(str)
    file_saved = Signal(str)
    current_file_changed = Signal(str)
    modification_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.tab_widget = TabWidget()
        self.layout.addWidget(self.tab_widget)
        self.editor_colors = None
        self.tab_widget.tab_close_requested.connect(self.close_tab)
        self.tab_widget.currentChanged.connect(self.on_current_tab_changed)
        self.create_new_tab()

    # O estado de cada aba vive no próprio widget (não em índices que mudam
    # ao arrastar/fechar abas).
    def _editors(self):
        return [self.tab_widget.widget(i) for i in range(self.tab_widget.count())]

    def _index_of(self, editor):
        return self.tab_widget.indexOf(editor)

    def create_new_tab(self, file_path=None):
        editor = MultiLanguageEditor()
        if self.editor_colors is not None:
            editor.editor.set_editor_colors(self.editor_colors)
        if file_path and editor.open_file(file_path) is not True:
            QMessageBox.warning(self, "Erro", f"Erro ao abrir arquivo: {getattr(editor, 'last_error', '')}")
            editor.deleteLater()
            return None
        index = self.tab_widget.add_tab(editor, file_path)
        editor.editor.document().modificationChanged.connect(
            lambda mod, ed=editor: self.on_editor_modified(ed, mod))
        if file_path:
            self.file_opened.emit(file_path)
        return index

    def apply_editor_colors(self, colors):
        self.editor_colors = colors
        for ed in self._editors():
            ed.editor.set_editor_colors(colors)

    def get_current_editor(self):
        w = self.tab_widget.currentWidget()
        return w if isinstance(w, MultiLanguageEditor) else None

    def get_editor_at_index(self, index):
        w = self.tab_widget.widget(index)
        return w if isinstance(w, MultiLanguageEditor) else None

    def on_editor_modified(self, editor, modified):
        i = self._index_of(editor)
        if i >= 0:
            self.tab_widget.set_tab_modified(i, modified)
        self.modification_changed.emit(self.has_unsaved_changes())

    def on_current_tab_changed(self, index):
        if index >= 0:
            self.current_file_changed.emit(self.get_current_file() or "")
            self.modification_changed.emit(self.has_unsaved_changes())

    def close_tab(self, index):
        editor = self.get_editor_at_index(index)
        if editor is None:
            return
        if editor.is_modified:
            self.tab_widget.setCurrentIndex(index)
            reply = QMessageBox.question(
                self, "Salvar Alterações",
                f"Deseja salvar as alterações em {self.tab_widget.tabText(index).removesuffix(' *')}?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel)
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.Save and not self.save_tab(index):
                return
        self.tab_widget.removeTab(index)
        editor.editor.release_index_buffer()
        editor.deleteLater()
        if self.tab_widget.count() == 0:
            self.create_new_tab()

    def save_tab(self, index=None):
        if index is None:
            index = self.tab_widget.currentIndex()
        editor = self.get_editor_at_index(index)
        if not editor:
            return False
        had_path = bool(editor.current_file)
        if not editor.save_file():
            return False
        self.tab_widget.set_tab_filename(index, editor.current_file)
        if not had_path:
            self.current_file_changed.emit(editor.current_file)
        self.file_saved.emit(editor.current_file)
        return True

    def save_current_file(self):
        return self.save_tab()

    def save_current_file_as(self):
        editor = self.get_current_editor()
        if not editor or not editor.save_file_as():
            return False
        index = self.tab_widget.currentIndex()
        self.tab_widget.set_tab_filename(index, editor.current_file)
        self.file_saved.emit(editor.current_file)
        self.current_file_changed.emit(editor.current_file)
        return True

    def save_all_files(self):
        for i in range(self.tab_widget.count()):
            ed = self.get_editor_at_index(i)
            if ed and ed.is_modified and not self.save_tab(i):
                return False
        return True

    def open_file(self, file_path):
        target = os.path.normcase(os.path.abspath(file_path))
        for i, ed in enumerate(self._editors()):
            if ed.current_file and os.path.normcase(os.path.abspath(ed.current_file)) == target:
                self.tab_widget.setCurrentIndex(i)
                return True
        # reaproveita a aba "Sem título" vazia e intacta
        cur = self.get_current_editor()
        reuse = (cur is not None and cur.current_file is None and not cur.is_modified
                 and not cur.editor.toPlainText() and self.tab_widget.count() == 1)
        index = self.create_new_tab(file_path)
        if index is None:
            return False
        self.tab_widget.setCurrentIndex(index)
        if reuse:
            self.tab_widget.removeTab(0)
            cur.deleteLater()
        return True

    def close_current_tab(self):
        i = self.tab_widget.currentIndex()
        if i >= 0:
            self.close_tab(i)

    def get_current_file(self):
        ed = self.get_current_editor()
        return ed.current_file if ed else None

    def has_unsaved_changes(self):
        return any(ed.is_modified for ed in self._editors())

    def get_supported_file_types(self):
        return FILE_FILTERS
