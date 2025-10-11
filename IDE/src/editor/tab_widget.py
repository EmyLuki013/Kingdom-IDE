from PySide6.QtWidgets import (QTabWidget, QTabBar, QWidget, QVBoxLayout, 
                              QLabel, QPushButton, QMenu, QApplication)
from PySide6.QtCore import Qt, Signal, QPoint
from PySide6.QtGui import QIcon, QMouseEvent, QContextMenuEvent
import os

class CloseButtonTabBar(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMovable(True)
        self.setTabsClosable(True)
        
    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MiddleButton:
            tab_index = self.tabAt(event.pos())
            if tab_index >= 0:
                self.tabCloseRequested.emit(tab_index)
        super().mousePressEvent(event)

class TabWidget(QTabWidget):
    tab_content_modified = Signal(int, bool)
    tab_close_requested = Signal(int)
    
    def __init__(self):
        super().__init__()
        self.setTabBar(CloseButtonTabBar())
        self.setDocumentMode(True)
        
        self.tabBar().tabCloseRequested.connect(self.on_tab_close_requested)
    
    def add_tab(self, widget, filename):
        """Adiciona uma nova aba"""
        index = self.addTab(widget, self.get_display_name(filename))
        self.setTabToolTip(index, filename)
        return index
    
    def get_display_name(self, filename):
        """Retorna o nome de exibição para a aba"""
        if not filename:
            return "Sem título *"
        return os.path.basename(filename)
    
    def set_tab_modified(self, index, modified):
        """Marca a aba como modificada ou não"""
        current_text = self.tabText(index)
        
        if modified and not current_text.endswith(" *"):
            self.setTabText(index, current_text + " *")
        elif not modified and current_text.endswith(" *"):
            self.setTabText(index, current_text[:-2])
    
    def set_tab_filename(self, index, filename):
        """Define o arquivo da aba e atualiza o display"""
        self.setTabText(index, self.get_display_name(filename))
        self.setTabToolTip(index, filename)
    
    def on_tab_close_requested(self, index):
        """Emite sinal quando fechar aba é solicitado"""
        self.tab_close_requested.emit(index)
    
    def contextMenuEvent(self, event: QContextMenuEvent):
        """Menu de contexto para as abas"""
        tab_index = self.tabBar().tabAt(event.pos())
        if tab_index >= 0:
            menu = QMenu(self)
            
            close_action = menu.addAction("Fechar")
            close_others_action = menu.addAction("Fechar Outros")
            close_all_action = menu.addAction("Fechar Todos")
            menu.addSeparator()
            copy_path_action = menu.addAction("Copiar Caminho")
            
            action = menu.exec_(self.mapToGlobal(event.pos()))
            
            if action == close_action:
                self.tab_close_requested.emit(tab_index)
            elif action == close_others_action:
                self.close_other_tabs(tab_index)
            elif action == close_all_action:
                self.close_all_tabs()
            elif action == copy_path_action:
                self.copy_tab_path(tab_index)
    
    def close_other_tabs(self, keep_index):
        """Fecha todas as abas exceto a especificada"""
        for i in range(self.count() - 1, -1, -1):
            if i != keep_index:
                self.tab_close_requested.emit(i)
    
    def close_all_tabs(self):
        """Fecha todas as abas"""
        for i in range(self.count() - 1, -1, -1):
            self.tab_close_requested.emit(i)
    
    def copy_tab_path(self, index):
        """Copia o caminho do arquivo da aba"""
        tooltip = self.tabToolTip(index)
        if tooltip and tooltip != "Sem título":
            QApplication.clipboard().setText(tooltip)