from PySide6.QtWidgets import QWidget, QVBoxLayout, QMessageBox
from PySide6.QtCore import Signal
import os

from .tab_widget import TabWidget
from .multi_language_editor import MultiLanguageEditor

class TabbedEditor(QWidget):
    file_opened = Signal(str)
    file_saved = Signal(str)
    current_file_changed = Signal(str)
    modification_changed = Signal(bool)
    
    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout()
        self.setLayout(self.layout)
        
        self.tab_widget = TabWidget()
        self.layout.addWidget(self.tab_widget)
        
        self.tab_widget.tab_close_requested.connect(self.close_tab)
        self.tab_widget.currentChanged.connect(self.on_current_tab_changed)
        
        self.unsaved_changes = {}
        self.file_paths = {}
        
        self.create_new_tab()
    
    def create_new_tab(self, file_path=None):
        """Cria uma nova aba"""
        editor = MultiLanguageEditor()
        
        if file_path:
            success = editor.open_file(file_path)
            if success is True:
                display_name = os.path.basename(file_path)
                index = self.tab_widget.add_tab(editor, file_path)
                self.file_paths[index] = file_path
                self.unsaved_changes[index] = False
                
                editor.editor.document().contentsChanged.connect(
                    lambda: self.on_editor_modified(index)
                )
                
                self.file_opened.emit(file_path)
                return index
            else:
                QMessageBox.warning(self, "Erro", f"Erro ao abrir arquivo: {success}")
                return None
        else:
            index = self.tab_widget.add_tab(editor, "")
            self.file_paths[index] = None
            self.unsaved_changes[index] = False
            
            editor.editor.document().contentsChanged.connect(
                lambda: self.on_editor_modified(index)
            )
            
            return index
    
    def get_current_editor(self):
        """Retorna o editor atual"""
        current_widget = self.tab_widget.currentWidget()
        return current_widget if isinstance(current_widget, MultiLanguageEditor) else None
    
    def get_editor_at_index(self, index):
        """Retorna o editor em um índice específico"""
        widget = self.tab_widget.widget(index)
        return widget if isinstance(widget, MultiLanguageEditor) else None
    
    def on_editor_modified(self, index):
        """Chamado quando o conteúdo do editor é modificado"""
        self.unsaved_changes[index] = True
        self.tab_widget.set_tab_modified(index, True)
        self.modification_changed.emit(True)
    
    def on_current_tab_changed(self, index):
        """Chamado quando a aba atual é alterada"""
        if index >= 0:
            current_file = self.file_paths.get(index)
            self.current_file_changed.emit(current_file)
            
            is_modified = self.unsaved_changes.get(index, False)
            self.modification_changed.emit(is_modified)
    
    def close_tab(self, index):
        """Fecha uma aba específica"""
        if self.unsaved_changes.get(index, False):
            reply = QMessageBox.question(
                self,
                "Salvar Alterações",
                f"Deseja salvar as alterações em {self.tab_widget.tabText(index)}?",
                QMessageBox.StandardButton.Save | 
                QMessageBox.StandardButton.Discard | 
                QMessageBox.StandardButton.Cancel
            )
            
            if reply == QMessageBox.StandardButton.Save:
                if not self.save_tab(index):
                    return
            elif reply == QMessageBox.StandardButton.Cancel:
                return
        
        widget = self.tab_widget.widget(index)
        if widget:
            widget.deleteLater()
        
        self.tab_widget.removeTab(index)
        
        self.remove_tab_data(index)
        
        if self.tab_widget.count() == 0:
            self.create_new_tab()
    
    def remove_tab_data(self, index):
        """Remove os dados de uma aba"""
        if index in self.file_paths:
            del self.file_paths[index]
        if index in self.unsaved_changes:
            del self.unsaved_changes[index]
        
        new_file_paths = {}
        new_unsaved_changes = {}
        
        for i in range(self.tab_widget.count()):
            widget = self.tab_widget.widget(i)
            if i < index:
                new_file_paths[i] = self.file_paths.get(i)
                new_unsaved_changes[i] = self.unsaved_changes.get(i, False)
            elif i > index:
                new_file_paths[i-1] = self.file_paths.get(i)
                new_unsaved_changes[i-1] = self.unsaved_changes.get(i, False)
        
        self.file_paths = new_file_paths
        self.unsaved_changes = new_unsaved_changes
    
    def save_tab(self, index=None):
        """Salva a aba especificada (ou a atual se None)"""
        if index is None:
            index = self.tab_widget.currentIndex()
        
        editor = self.get_editor_at_index(index)
        if not editor:
            return False
        
        file_path = self.file_paths.get(index)
        
        if file_path:
            success = editor.save_file()
            if success:
                self.unsaved_changes[index] = False
                self.tab_widget.set_tab_modified(index, False)
                self.file_saved.emit(file_path)
                return True
        else:
            success = editor.save_file_as()
            if success:
                new_file_path = editor.current_file
                self.file_paths[index] = new_file_path
                self.unsaved_changes[index] = False
                self.tab_widget.set_tab_filename(index, new_file_path)
                self.tab_widget.set_tab_modified(index, False)
                self.file_saved.emit(new_file_path)
                return True
        
        return False
    
    def save_current_file(self):
        """Salva o arquivo atual"""
        return self.save_tab()
    
    def save_all_files(self):
        """Salva todos os arquivos abertos"""
        for index in range(self.tab_widget.count()):
            if self.unsaved_changes.get(index, False):
                if not self.save_tab(index):
                    return False
        return True
    
    def open_file(self, file_path):
        """Abre um arquivo em nova aba"""
        for index, path in self.file_paths.items():
            if path == file_path:
                self.tab_widget.setCurrentIndex(index)
                return True
        
        index = self.create_new_tab(file_path)
        if index is not None:
            self.tab_widget.setCurrentIndex(index)
            return True
        return False
    
    def close_current_tab(self):
        """Fecha a aba atual"""
        current_index = self.tab_widget.currentIndex()
        if current_index >= 0:
            self.close_tab(current_index)
    
    def get_current_file(self):
        """Retorna o arquivo atual"""
        current_index = self.tab_widget.currentIndex()
        return self.file_paths.get(current_index)
    
    def has_unsaved_changes(self):
        """Verifica se há alterações não salvas"""
        return any(self.unsaved_changes.values())