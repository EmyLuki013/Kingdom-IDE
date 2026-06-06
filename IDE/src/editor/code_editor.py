from PySide6.QtGui import QFont, QTextCursor, QColor, QPainter, QTextFormat
from PySide6.QtWidgets import (QWidget, QPlainTextEdit, QVBoxLayout,
                              QFileDialog, QStatusBar)
from PySide6.QtCore import Qt, QTimer, QSize, QRect
import os

from .highlighters.python_highlighter import PythonHighlighter
from .highlighters.cpp_highlighter import CppHighlighter
from .highlighters.javascript_highlighter import JavaScriptHighlighter
from .highlighters.java_highlighter import JavaHighlighter
from .highlighters.c_highlighter import CHighlighter

# Import do code folding
from .code_folding import CodeFoldingManager

class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
    
    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)
    
    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)

class CodeEditor(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setFont(QFont("Consolas", 12))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        
        self.highlighters = {
            '.py': PythonHighlighter,
            '.cpp': CppHighlighter, '.cc': CppHighlighter, '.cxx': CppHighlighter, '.h': CppHighlighter, '.hpp': CppHighlighter,
            '.c': CHighlighter,
            '.js': JavaScriptHighlighter, '.jsx': JavaScriptHighlighter, '.ts': JavaScriptHighlighter, '.tsx': JavaScriptHighlighter,
            '.java': JavaHighlighter,
        }
        
        self.current_highlighter = None
        self.current_language = None
        
        # Code folding manager
        self.folding_manager = CodeFoldingManager(self)
        
        self.line_number_area = LineNumberArea(self)
        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        
        self.setTabStopDistance(40)
        
        self.setInputMethodHints(Qt.InputMethodHint.ImhMultiLine | 
                               Qt.InputMethodHint.ImhNoPredictiveText)
        
        self._is_modified = False
        self.document().contentsChanged.connect(self._on_modification_change)
        
        # Conectar sinal de cursor position changed para atualizar margem de fold
        self.cursorPositionChanged.connect(self.update_fold_area)
    
    def set_language(self, file_extension):
        """Define o highlighter baseado na extensão do arquivo"""
        if self.current_highlighter:
            self.current_highlighter.setDocument(None)
        
        highlighter_class = self.highlighters.get(file_extension.lower())
        if highlighter_class:
            self.current_highlighter = highlighter_class(self.document())
            self.current_language = file_extension
        else:
            self.current_highlighter = None
            self.current_language = None
        
        # Atualiza linguagem no folding manager
        if hasattr(self, 'folding_manager'):
            self.folding_manager.detect_language()
    
    def get_supported_languages(self):
        """Retorna a lista de linguagens suportadas"""
        extensions = {}
        for ext, highlighter in self.highlighters.items():
            lang_name = highlighter.__name__.replace('Highlighter', '')
            if ext not in extensions:
                extensions[ext] = lang_name
        return extensions
    
    def detect_language_from_filename(self, filename):
        """Detecta a linguagem baseada no nome do arquivo"""
        if not filename:
            return None
        
        _, ext = os.path.splitext(filename)
        return ext.lower()
    
    def line_number_area_width(self):
        digits = len(str(max(1, self.blockCount())))
        # +20 pixels para os botões de fold
        space = 30 + self.fontMetrics().horizontalAdvance('9') * digits
        return space
    
    def update_line_number_area_width(self):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)
    
    def update_line_numbers_display(self):
        """Atualiza a exibição dos números de linha"""
        self.update_line_number_area_width()
        self.line_number_area.update()
    
    def update_line_number_area_width(self):
        """Atualiza a largura da área de números de linha"""
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)
        # Força atualização da área
        if hasattr(self, 'line_number_area'):
            self.line_number_area.update()
    
    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), 
                                       self.line_number_area.width(), 
                                       rect.height())
        
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width()
    
    def update_fold_area(self):
        """Atualiza a área de fold (chamado quando cursor move)"""
        self.line_number_area.update()
    
    # Atualize o método line_number_area_paint_event
    def line_number_area_paint_event(self, event):
        painter = QPainter(self.line_number_area)
        
        # Verifica se o painter está ativo
        if not painter.isActive():
            return
        
        painter.fillRect(event.rect(), QColor("#1E1E1E"))
        
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()
        
        font = painter.font()
        font.setFamily("Consolas")
        font.setPointSize(12)
        painter.setFont(font)
        
        # Encontrar blocos dobráveis
        foldable_blocks = self.folding_manager.foldable_blocks if hasattr(self, 'folding_manager') else []
        
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                
                # Área do número da linha
                number_rect = QRect(0, int(top), 
                                   self.line_number_area.width() - 20, 
                                   self.fontMetrics().height())
                painter.setPen(QColor("#858585"))
                painter.drawText(number_rect, Qt.AlignmentFlag.AlignRight, number)
                
                # Desenhar botão de fold se esta linha tem bloco dobrável
                for start, end in foldable_blocks:
                    if block_number == start:
                        # Área do botão
                        button_rect = QRect(self.line_number_area.width() - 18, 
                                           int(top) + 3, 12, 12)
                        
                        # Desenhar botão
                        painter.setPen(QColor("#666666"))
                        painter.setBrush(QColor("#2D2D2D"))
                        painter.drawRect(button_rect)
                        
                        # Desenhar símbolo
                        painter.setPen(QColor("#CCCCCC"))
                        if start in self.folding_manager.folded_blocks:
                            # Dobrado - desenha [+]
                            painter.drawLine(button_rect.x() + 3, button_rect.y() + 6,
                                           button_rect.x() + 9, button_rect.y() + 6)
                        else:
                            # Não dobrado - desenha [-]
                            painter.drawLine(button_rect.x() + 3, button_rect.y() + 6,
                                           button_rect.x() + 9, button_rect.y() + 6)
                            painter.drawLine(button_rect.x() + 6, button_rect.y() + 3,
                                           button_rect.x() + 6, button_rect.y() + 9)
                        break
                    
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            block_number += 1
        
        painter.end()  # Importante: finalizar o painter

    # Atualize o método setPlainText
    def setPlainText(self, text):
        """Sobrescreve setPlainText para limpar estado de folding"""
        # Salva o estado atual de modificação
        was_modified = self._is_modified
        
        super().setPlainText(text)
        
        # Limpa o estado de folding
        if hasattr(self, 'folding_manager'):
            self.folding_manager.clear_folds()
            self.folding_manager.rebuild_foldable_blocks()
        
        # Restaura estado
        self._is_modified = was_modified
    
    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.line_number_area.setGeometry(QRect(cr.left(), cr.top(),
                                             self.line_number_area_width(), 
                                             cr.height()))
    
    def mousePressEvent(self, event):
        """Trata clique nos botões de fold"""
        # Verifica se o clique foi na área dos botões de fold
        line_number_area_width = self.line_number_area.width()
        
        if event.x() >= line_number_area_width - 20 and event.x() <= line_number_area_width:
            # Converte a posição do evento para coordenadas do viewport
            viewport_pos = self.viewport().mapFrom(self, event.pos())
            cursor = self.cursorForPosition(viewport_pos)
            line_number = cursor.blockNumber()
            
            print(f"Clique detectado na linha: {line_number}")
            
            # Tenta alternar o fold
            if hasattr(self, 'folding_manager'):
                result = self.folding_manager.toggle_fold(line_number)
                if result:
                    event.accept()
                    # Atualiza a view
                    self.viewport().update()
                    self.line_number_area.update()
                    return
        
        super().mousePressEvent(event)
    
    def _on_modification_change(self):
        self._is_modified = True
        if hasattr(self.parent(), 'update_title'):
            self.parent().update_title(True)
    
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Return:
            cursor = self.textCursor()
            current_line = cursor.block().text()
            
            indentation = len(current_line) - len(current_line.lstrip())
            
            if current_line.rstrip().endswith(':'):
                indentation += 4
            
            super().keyPressEvent(event)
            cursor.insertText(" " * indentation)
        else:
            super().keyPressEvent(event)