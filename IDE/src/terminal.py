from PySide6.QtWidgets import (QPlainTextEdit, QVBoxLayout, QWidget, 
                              QScrollBar, QApplication)
from PySide6.QtCore import (QProcess, Qt, QTimer, QByteArray, 
                           QIODevice, Signal, QProcessEnvironment)
from PySide6.QtGui import QTextCursor, QColor, QFont, QKeyEvent, QTextCharFormat
import os
import platform
import re

class Terminal(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()
        self.setup_terminal()
        
        self.setFocus()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setUndoRedoEnabled(False)
        
        self.history = []
        self.history_index = 0
        self.current_command = ""
        self.pending_command = ""
        
        # Configuração para Windows
        if platform.system() == "Windows":
            # Habilita sequências ANSI no Windows 10+
            os.system("")
        
    def handle_shell_output(self, data, is_error=False):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        
        self.process_ansi_sequences(data, cursor)
        
        self.moveCursor(QTextCursor.End)
        self.ensureCursorVisible()

    def process_ansi_sequences(self, text, cursor):
        # Mapeamento de cores ANSI para cores RGB
        ansi_colors = {
            '0': None,  # Reset
            '30': QColor('#000000'),  # Preto
            '31': QColor('#FF0000'),  # Vermelho
            '32': QColor('#00FF00'),  # Verde
            '33': QColor('#FFFF00'),  # Amarelo
            '34': QColor('#0000FF'),  # Azul
            '35': QColor('#FF00FF'),  # Magenta
            '36': QColor('#00FFFF'),  # Ciano
            '37': QColor('#FFFFFF'),  # Branco
            '90': QColor('#808080'),  # Cinza
            '91': QColor('#FF8080'),  # Vermelho claro
            '92': QColor('#80FF80'),  # Verde claro
            '93': QColor('#FFFF80'),  # Amarelo claro
            '94': QColor('#8080FF'),  # Azul claro
            '95': QColor('#FF80FF'),  # Magenta claro
            '96': QColor('#80FFFF'),  # Ciano claro
            '97': QColor('#FFFFFF'),  # Branco
        }
        
        # Processa sequências ANSI
        parts = re.split(r'(\x1b\[[0-9;]*m)', text)
        current_format = QTextCharFormat()
        
        for part in parts:
            if part.startswith('\x1b['):
                # É uma sequência de controle ANSI
                codes = part[2:-1].split(';')
                for code in codes:
                    if code in ansi_colors:
                        color = ansi_colors[code]
                        if color:
                            current_format.setForeground(color)
                        else:
                            # Reset para cor padrão
                            current_format = QTextCharFormat()
                            current_format.setForeground(QColor('#D4D4D4'))
            else:
                # É texto normal
                if part:
                    cursor.setCharFormat(current_format)
                    cursor.insertText(part)
                
    def setup_ui(self):
        self.setFont(QFont("Consolas", 11))
        self.setStyleSheet("""
            QPlainTextEdit {
                background-color: #1E1E1E;
                color: #D4D4D4;
                selection-background-color: #264F78;
                border: none;
            }
        """)
        
        scroll_bar = self.verticalScrollBar()
        scroll_bar.setStyleSheet("""
            QScrollBar:vertical {
                background: #252526;
                width: 12px;
                margin: 0px;
                border: none;
            }
            QScrollBar::handle:vertical {
                background: #3E3E42;
                min-height: 20px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical:hover {
                background: #4E4E52;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)
    
    def setup_terminal(self):
        self.process = QProcess()
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        
        env = QProcessEnvironment.systemEnvironment()
        
        # Configura variáveis de ambiente para melhor suporte a cores
        if platform.system() == "Windows":
            env.insert("TERM", "xterm-256color")
            env.insert("ANSICON", "ON")
        else:
            env.insert("TERM", "xterm-256color")
            env.insert("COLORTERM", "truecolor")
        
        self.process.setProcessEnvironment(env)
        
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.readyReadStandardError.connect(self.read_error)
        self.process.started.connect(self.on_process_start)
        self.process.finished.connect(self.on_process_finished)

        if platform.system() == "Windows":
            # Usa PowerShell para melhor suporte a cores
            self.process.start("powershell.exe", ["-NoExit", "-Command", "prompt 'PS $($pwd.Path)> '"])
        else:
            # Linux/Mac
            self.process.start("/bin/bash", ["-i"])
    
    def on_process_start(self):
        self.moveCursor(QTextCursor.End)
        self.pending_command = ""
        # Envia comando inicial para configurar prompt colorido
        if platform.system() == "Windows":
            self.process.write(b'function prompt { "PS " + $($pwd.Path) + "> " }\n')
        else:
            self.process.write(b'export PS1="\\[\\033[1;32m\\]\\u@\\h:\\w\\$\\[\\033[0m\\] "\n')

    def on_process_finished(self, exit_code, exit_status):
        self.insertPlainText(f"\nProcesso terminou com código: {exit_code}\n")

    def read_output(self):
        data = self.process.readAllStandardOutput().data()
        try:
            decoded_data = data.decode('utf-8', errors='replace')
            self.handle_shell_output(decoded_data)
        except UnicodeDecodeError:
            # Tenta decoding alternativo para Windows
            try:
                decoded_data = data.decode('cp1252', errors='replace')
                self.handle_shell_output(decoded_data)
            except:
                self.handle_shell_output(f"[Binary data: {len(data)} bytes]")

    def read_error(self):
        data = self.process.readAllStandardError().data()
        try:
            decoded_data = data.decode('utf-8', errors='replace')
            self.handle_shell_output(decoded_data, is_error=True)
        except UnicodeDecodeError:
            try:
                decoded_data = data.decode('cp1252', errors='replace')
                self.handle_shell_output(decoded_data, is_error=True)
            except:
                self.handle_shell_output(f"[Error binary data: {len(data)} bytes]", is_error=True)

    def keyPressEvent(self, event: QKeyEvent):
        key = event.key()
        modifiers = event.modifiers()
        cursor = self.textCursor()
        
        if key == Qt.Key_Return or key == Qt.Key_Enter:
            self.execute_command()
            event.accept()
        elif key == Qt.Key_Backspace:
            if cursor.positionInBlock() > 0:
                super().keyPressEvent(event)
                self.pending_command = self.pending_command[:-1]
        elif key == Qt.Key_Up:
            self.navigate_history(-1)
            event.accept()
        elif key == Qt.Key_Down:
            self.navigate_history(1)
            event.accept()
        elif key == Qt.Key_C and modifiers == Qt.ControlModifier:
            self.process.kill()
            event.accept()
        elif key == Qt.Key_L and modifiers == Qt.ControlModifier:
            self.clear()
            event.accept()
        elif key == Qt.Key_V and modifiers == Qt.ControlModifier:
            # Ctrl+V para colar
            clipboard = QApplication.clipboard()
            text = clipboard.text()
            if text:
                self.insertPlainText(text)
                self.pending_command += text
        else:
            if event.text():
                super().keyPressEvent(event)
                self.pending_command += event.text()

    def execute_command(self, command=None):
        """Executa um comando no terminal"""
        if command:  # Se receber um comando externo
            cmd_to_execute = command
        else:  # Comando digitado pelo usuário
            cmd_to_execute = self.pending_command.strip()
            
        if cmd_to_execute:
            # Adiciona ao histórico
            if not command:  # Só adiciona ao histórico se for comando do usuário
                self.history.append(cmd_to_execute)
                self.history_index = len(self.history)
            
            if cmd_to_execute.lower() in ["cls", "clear"]:
                self.clear()
            else:
                # Envia o comando para o processo
                if platform.system() == "Windows":
                    self.process.write(f"{cmd_to_execute}\r\n".encode())
                else:
                    self.process.write(f"{cmd_to_execute}\n".encode())
            
            if not command:  # Limpa apenas se for comando do usuário
                self.pending_command = ""
        
        self.moveCursor(QTextCursor.End)

    def navigate_history(self, direction):
        if not self.history:
            return
            
        self.history_index = max(0, min(self.history_index + direction, len(self.history)))
        
        if 0 <= self.history_index < len(self.history):
            # Remove a linha atual
            cursor = self.textCursor()
            cursor.select(QTextCursor.LineUnderCursor)
            cursor.removeSelectedText()
            
            # Insere o comando do histórico
            self.pending_command = self.history[self.history_index]
            self.insertPlainText(self.pending_command)
        
        self.moveCursor(QTextCursor.End)

    def clear(self):
        """Limpa o terminal"""
        self.clear()
        self.moveCursor(QTextCursor.End)

    def closeEvent(self, event):
        if self.process.state() == QProcess.Running:
            self.process.terminate()
            if not self.process.waitForFinished(1000):
                self.process.kill()
        super().closeEvent(event)
