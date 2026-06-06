# editor/code_folding.py
from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextCursor
import re

class CodeFoldingManager(QObject):
    """Gerencia code folding usando setVisible() do Qt"""
    
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.folded_blocks = set()  # Conjunto de linhas iniciais que estão dobradas
        self.foldable_blocks = []   # Lista de (start_line, end_line)
        self.current_language = 'python'  # Inicializa com um valor padrão
        self._update_timer = None
        
        # Conecta o sinal para atualizar quando o documento mudar
        self.editor.document().contentsChanged.connect(self.on_document_changed)
        
    def on_document_changed(self):
        """Reconstroi a lista de blocos dobráveis quando o documento muda"""
        # Pequeno delay para evitar muitas reconstruções
        if self._update_timer is None:
            self._update_timer = QTimer()
            self._update_timer.setSingleShot(True)
            self._update_timer.timeout.connect(self.rebuild_foldable_blocks)
        else:
            self._update_timer.stop()
        
        self._update_timer.start(500)
    
    def rebuild_foldable_blocks(self):
        """Reconstrói a lista de blocos que podem ser dobrados"""
        try:
            self.foldable_blocks = self.find_foldable_blocks()
            # Atualiza a área de números de linha para mostrar/esconder botões
            if hasattr(self.editor, 'line_number_area'):
                self.editor.line_number_area.update()
        except Exception as e:
            print(f"Erro ao reconstruir blocos: {e}")
    
    def detect_language(self):
        """Detecta a linguagem baseada no arquivo"""
        try:
            if hasattr(self.editor, 'current_language') and self.editor.current_language:
                file_ext = self.editor.current_language
            else:
                file_ext = '.py'
            
            language_map = {
                '.py': 'python',
                '.cpp': 'c_style', '.cc': 'c_style', '.cxx': 'c_style',
                '.c': 'c_style', '.h': 'c_style', '.hpp': 'c_style',
                '.js': 'c_style', '.jsx': 'c_style', '.ts': 'c_style', '.tsx': 'c_style',
                '.java': 'c_style'
            }
            
            self.current_language = language_map.get(file_ext, 'python')
            print(f"Linguagem detectada: {self.current_language}")
            self.rebuild_foldable_blocks()
        except Exception as e:
            print(f"Erro ao detectar linguagem: {e}")
            self.current_language = 'python'
        
    def find_foldable_blocks(self):
        """Encontra blocos que podem ser dobrados"""
        blocks = []
        try:
            document = self.editor.document()
            if not document:
                return blocks
            
            if self.current_language == 'python':
                blocks = self._find_python_blocks(document)
            else:
                blocks = self._find_cstyle_blocks(document)
        except Exception as e:
            print(f"Erro ao encontrar blocos: {e}")
        
        return blocks
    
    def _find_python_blocks(self, document):
        """Encontra blocos Python baseado em indentação"""
        blocks = []
        try:
            block = document.begin()
            block_number = 0
            
            while block.isValid():
                text = block.text()
                
                # Verifica se é início de bloco (termina com :)
                if text.strip() and text.rstrip().endswith(':'):
                    # Encontra o fim do bloco
                    end_line = self._find_python_block_end(block)
                    if end_line > block_number + 1:  # Bloco precisa ter pelo menos 2 linhas
                        blocks.append((block_number, end_line))
                
                block = block.next()
                block_number += 1
        except Exception as e:
            print(f"Erro em _find_python_blocks: {e}")
        
        return blocks
    
    def _find_python_block_end(self, start_block):
        """Encontra o fim de um bloco Python"""
        try:
            if not start_block.isValid():
                return start_block.blockNumber()
            
            start_text = start_block.text()
            start_indent = len(start_text) - len(start_text.lstrip())
            
            block = start_block.next()
            last_valid_line = start_block.blockNumber()
            
            while block.isValid():
                text = block.text()
                
                if text.strip():  # Linha não vazia
                    current_indent = len(text) - len(text.lstrip())
                    
                    # Se a indentação voltou ao mesmo nível ou menor
                    if current_indent <= start_indent:
                        # Verifica se é elif/else/except/finally (continuam o bloco)
                        stripped = text.lstrip()
                        if not (stripped.startswith('elif ') or 
                               stripped.startswith('else:') or
                               stripped.startswith('except ') or
                               stripped.startswith('finally:')):
                            return last_valid_line
                
                last_valid_line = block.blockNumber()
                block = block.next()
        except Exception as e:
            print(f"Erro em _find_python_block_end: {e}")
            return start_block.blockNumber()
        
        # Fim do documento
        return last_valid_line
    
    def _find_cstyle_blocks(self, document):
        """Encontra blocos C-style baseado em {}"""
        blocks = []
        try:
            block = document.begin()
            block_number = 0
            stack = []
            
            while block.isValid():
                text = block.text()
                
                # Procura por abre chaves
                if '{' in text:
                    open_count = text.count('{')
                    close_count = text.count('}')
                    
                    for _ in range(open_count - close_count):
                        stack.append(block_number)
                    
                    # Se fechou mais do que abriu
                    if close_count > open_count and stack:
                        for _ in range(close_count - open_count):
                            if stack:
                                start = stack.pop()
                                if block_number > start + 1:
                                    blocks.append((start, block_number))
                
                # Procura por fecha chaves
                if '}' in text and stack:
                    close_count = text.count('}')
                    for _ in range(close_count):
                        if stack:
                            start = stack.pop()
                            if block_number > start + 1:
                                blocks.append((start, block_number))
                
                block = block.next()
                block_number += 1
        except Exception as e:
            print(f"Erro em _find_cstyle_blocks: {e}")
        
        return blocks
    
    def fold_block(self, start_line, end_line):
        """Dobra um bloco de código usando setVisible"""
        if start_line in self.folded_blocks:
            return False
        
        print(f"Dobrando bloco: linha {start_line} até {end_line}")
        
        try:
            document = self.editor.document()
            
            # Esconde as linhas do bloco (exceto a primeira)
            for line in range(start_line + 1, end_line + 1):
                current_block = document.findBlockByNumber(line)
                if current_block.isValid():
                    current_block.setVisible(False)
            
            # Marca como dobrado
            self.folded_blocks.add(start_line)
            
            # Força atualização da view
            self.editor.document().markContentsDirty(0, document.characterCount())
            self.editor.viewport().update()
            if hasattr(self.editor, 'line_number_area'):
                self.editor.line_number_area.update()
            
            return True
        except Exception as e:
            print(f"Erro ao dobrar bloco: {e}")
            return False
    
    def unfold_block(self, start_line):
        """Desdobra um bloco de código"""
        if start_line not in self.folded_blocks:
            return False
        
        print(f"Desdobrando bloco: linha {start_line}")
        
        try:
            # Encontra o fim do bloco
            end_line = None
            for s, e in self.foldable_blocks:
                if s == start_line:
                    end_line = e
                    break
            
            if end_line is None:
                return False
            
            document = self.editor.document()
            
            # Mostra as linhas novamente
            for line in range(start_line + 1, end_line + 1):
                current_block = document.findBlockByNumber(line)
                if current_block.isValid():
                    current_block.setVisible(True)
            
            # Remove da lista de dobrados
            self.folded_blocks.discard(start_line)
            
            # Força atualização
            self.editor.document().markContentsDirty(0, document.characterCount())
            self.editor.viewport().update()
            if hasattr(self.editor, 'line_number_area'):
                self.editor.line_number_area.update()
            
            return True
        except Exception as e:
            print(f"Erro ao desdobrar bloco: {e}")
            return False
    
    def toggle_fold(self, line_number):
        """Alterna o estado de fold na linha especificada"""
        try:
            # Verifica se a linha é início de algum bloco
            for start, end in self.foldable_blocks:
                if line_number == start:
                    if start in self.folded_blocks:
                        return self.unfold_block(start)
                    else:
                        return self.fold_block(start, end)
        except Exception as e:
            print(f"Erro ao alternar fold: {e}")
        
        return False
    
    def clear_folds(self):
        """Remove todas as dobras"""
        try:
            for start_line in list(self.folded_blocks):
                self.unfold_block(start_line)
        except Exception as e:
            print(f"Erro ao limpar dobras: {e}")
    
    def is_folded(self, line_number):
        """Verifica se uma linha está dobrada"""
        return line_number in self.folded_blocks