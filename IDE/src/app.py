from PySide6.QtWidgets import (QApplication, QMainWindow, QDockWidget, QLabel,
                              QWidget, QVBoxLayout, QFileDialog, QMessageBox)
from PySide6.QtCore import Qt, QSettings
from PySide6.QtGui import QAction, QKeySequence, QShortcut, QActionGroup
from pathlib import Path
import os

from editor.tabbed_editor import TabbedEditor
from file_explorer import FileExplorer
from terminal import Terminal
from styles.theme_config import ThemeConfig
from editor.editor_theme import colors_from_stylesheet
from editor.python_intel import intel_service
from editor.project_dialog import ProjectIndexDialog
from discord_presence import DiscordPresence

class KingdomIDE(QMainWindow):
    def __init__(self, work_root_path=None):
        super().__init__()
        self.setWindowTitle("Kingdom IDE")
        self.resize(1200, 800)
        
        self.work_root_path = Path(work_root_path) if work_root_path else None
        self.editor = None
        self.editor_dock = None
        self.file_explorer = None
        self.current_file = None
        self.terminal = None
        self.theme_config = ThemeConfig()
        
        self.setup_theme()
        self.setup_docks()
        self.create_menu_bar()
        self.setup_terminal()
        self.setup_project_index()
        
        settings = QSettings("KingdomIDE", "Layout")
        if settings.value("geometry"):
            self.restoreGeometry(settings.value("geometry"))
        if settings.value("window_state"):
            self.restoreState(settings.value("window_state"))
                
        self.setup_shortcuts()
        
        self.discord = DiscordPresence(application_id="1583977799494930545")
        self.discord.start()
    
    def setup_theme(self):
        """Configura o tema inicial"""
        self.apply_theme("dark")
    
    def apply_theme(self, theme_name):
        """Aplica um tema específico"""
        try:
            theme_css = self.theme_config.load_theme_from_file(theme_name)
            self.setStyleSheet(theme_css)
            self.theme_config.current_theme = theme_name
            self.apply_editor_colors(theme_css)
            
            settings = QSettings("KingdomIDE", "Layout")
            settings.setValue("theme", theme_name)
            
            self.update_theme_menu()
            
        except Exception as e:
            print(f"Erro ao aplicar tema {theme_name}: {e}")
    
    # ------------------------------------------------------------ índice
    def setup_project_index(self):
        """Indexa os .py do diretório de trabalho (classes, métodos, atributos...)
        para o autocomplete conhecer o código do seu próprio projeto."""
        self.index_label = QLabel("")
        self.statusBar().addPermanentWidget(self.index_label)
        svc = intel_service()
        svc.use_venv = self.venv_index_enabled()
        svc.indexStatus.connect(self.index_label.setText)
        svc.indexProgress.connect(lambda d, t: self.index_label.setText(f"Indexando… {d}/{t}") if d < t else None)
        if self.work_root_path:
            svc.set_project_root(self.work_root_path)

    @staticmethod
    def venv_index_enabled():
        return QSettings("KingdomIDE", "Layout").value("index/venv", True, type=bool)

    def toggle_venv_index(self, enabled):
        """Liga/desliga a leitura (sob demanda) dos pacotes do venv do projeto."""
        QSettings("KingdomIDE", "Layout").setValue("index/venv", bool(enabled))
        intel_service().set_use_venv(enabled)
        self.statusBar().showMessage("Pacotes do venv " + ("serão indexados sob demanda" if enabled
                                                            else "não serão indexados"))

    def reindex_project(self):
        if not self.work_root_path:
            self.statusBar().showMessage("Defina um diretório de trabalho para indexar o projeto")
            return
        intel_service().reindex()

    def clear_index_cache(self):
        intel_service().clear_cache()
        self.reindex_project()

    def show_project_index(self):
        dlg = ProjectIndexDialog(intel_service().index, self)
        dlg.open_requested.connect(self._open_at_line)
        dlg.exec()

    def _open_at_line(self, path, line):
        self.open_file_in_editor(path)
        cur = self.editor.get_current_editor()
        if cur:
            cur.editor.goto_line(line)

    def apply_editor_colors(self, css=None):
        """Ajusta as cores do editor (realce, gutter, popup) ao tema ativo"""
        if css is not None:
            self._editor_css = css
        if getattr(self, 'editor', None) is not None and getattr(self, '_editor_css', None):
            self.editor.apply_editor_colors(colors_from_stylesheet(self._editor_css))

    def update_theme_menu(self):
        """Atualiza o menu de temas com marcação no tema atual"""
        if hasattr(self, 'theme_menu'):
            for action in self.theme_menu.actions():
                theme_name = action.data()
                if theme_name == self.theme_config.current_theme:
                    action.setChecked(True)
                else:
                    action.setChecked(False)

    def setup_shortcuts(self):   
        self.shortcut_new_tab = QShortcut(QKeySequence("Ctrl+T"), self)
        self.shortcut_new_tab.activated.connect(self.new_file)
        
        self.shortcut_close_tab = QShortcut(QKeySequence("Ctrl+W"), self)
        self.shortcut_close_tab.activated.connect(self.close_current_tab)
        
        self.shortcut_next_tab = QShortcut(QKeySequence("Ctrl+Tab"), self)
        self.shortcut_next_tab.activated.connect(self.next_tab)
        
        self.shortcut_prev_tab = QShortcut(QKeySequence("Ctrl+Shift+Tab"), self)
        self.shortcut_prev_tab.activated.connect(self.previous_tab)

        self.shortcut_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self.shortcut_save.activated.connect(self.save_current_file)
        
        if self.file_explorer:
            ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
            for attr, seq, fn in (("shortcut_new_file", "Ctrl+N", self.file_explorer.create_new_file),
                                  ("shortcut_rename", "F2", self.file_explorer.rename_selected),
                                  ("shortcut_delete", "Delete", self.file_explorer.delete_selected)):
                sc = QShortcut(QKeySequence(seq), self.file_explorer)
                sc.setContext(ctx)
                sc.activated.connect(fn)
                setattr(self, attr, sc)

    def close_current_tab(self):
        """Fecha a aba atual"""
        self.editor.close_current_tab()

    def next_tab(self):
        """Vai para a próxima aba"""
        current_index = self.editor.tab_widget.currentIndex()
        next_index = (current_index + 1) % self.editor.tab_widget.count()
        self.editor.tab_widget.setCurrentIndex(next_index)

    def previous_tab(self):
        """Vai para a aba anterior"""
        current_index = self.editor.tab_widget.currentIndex()
        prev_index = (current_index - 1) % self.editor.tab_widget.count()
        self.editor.tab_widget.setCurrentIndex(prev_index)

    def setup_terminal(self):
        self.terminal = Terminal()
        terminal_dock = QDockWidget("Terminal", self)
        terminal_dock.setWidget(self.terminal)
        terminal_dock.setFixedHeight(200)
        self.addDockWidget(Qt.BottomDockWidgetArea, terminal_dock)
        
        settings = QSettings("KingdomIDE", "Terminal")
        if settings.value("geometry"):
            terminal_dock.restoreGeometry(settings.value("geometry"))
            
    def setup_docks(self):
        self.create_editor_dock()
        
        self.create_file_explorer_dock()
        
        self.setCorner(Qt.Corner.TopLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.TopRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)
        
        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks |
            QMainWindow.DockOption.AllowTabbedDocks |
            QMainWindow.DockOption.GroupedDragging
        )
    
    def create_file_explorer_dock(self):
        self.file_explorer = FileExplorer(self, self.work_root_path)
        self.file_explorer.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.file_explorer)
        
        self.file_explorer.file_opened.connect(self.open_file_in_editor)
        self.file_explorer.file_created.connect(self.open_file_in_editor)
        
        if self.file_explorer:
            self.file_explorer.file_execute_requested.connect(self.execute_file)
    
    def create_menu_bar(self):
        menu_bar = self.menuBar()
        
        file_menu = menu_bar.addMenu("Arquivo")
        
        change_dir_action = QAction("Mudar Diretório de Trabalho", self)
        change_dir_action.triggered.connect(self.change_work_directory)
        file_menu.addAction(change_dir_action)
        
        new_action = QAction("Novo", self)
        new_action.triggered.connect(self.new_file)
        file_menu.addAction(new_action)
        
        open_action = QAction("Abrir...", self)
        open_action.triggered.connect(self.open_file_dialog)
        file_menu.addAction(open_action)
        
        save_action = QAction("Salvar", self)
        save_action.triggered.connect(self.save_current_file)
        file_menu.addAction(save_action)
        
        save_as_action = QAction("Salvar Como...", self)
        save_as_action.triggered.connect(self.save_file_as)
        file_menu.addAction(save_as_action)
        
        file_menu.addSeparator()
        
        exit_action = QAction("Sair", self)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)
        
        if self.editor:
            edit_menu = menu_bar.addMenu("Editar")
            
            undo_action = QAction("Desfazer", self)
            undo_action.triggered.connect(self.undo)
            edit_menu.addAction(undo_action)
            
            redo_action = QAction("Refazer", self)
            redo_action.triggered.connect(self.redo)
            edit_menu.addAction(redo_action)
            edit_menu.addSeparator()
            for label, fn in (("Recortar", self.cut), ("Copiar", self.copy), ("Colar", self.paste),
                              ("Selecionar tudo", self.select_all)):
                act = QAction(label, self)
                act.triggered.connect(fn)
                edit_menu.addAction(act)
            edit_menu.addSeparator()
            for label, fn in (("Localizar...\tCtrl+F", lambda: self._cur(lambda e: e.find_bar.show_find(False))),
                              ("Substituir...\tCtrl+H", lambda: self._cur(lambda e: e.find_bar.show_find(True))),
                              ("Ir para a linha...\tCtrl+G", lambda: self._cur(lambda e: e.goto_line_dialog()))):
                act = QAction(label, self)
                act.triggered.connect(fn)
                edit_menu.addAction(act)
        
        tools_menu = menu_bar.addMenu("Ferramentas")
        for label, fn in (("Reindexar projeto", self.reindex_project),
                          ("Limpar cache do índice e reindexar", self.clear_index_cache),
                          ("Explorar estrutura indexada…", self.show_project_index)):
            act = QAction(label, self)
            act.triggered.connect(fn)
            tools_menu.addAction(act)
        self.venv_action = QAction("Indexar pacotes do venv (sob demanda)", self)
        self.venv_action.setCheckable(True)
        self.venv_action.setChecked(self.venv_index_enabled())
        self.venv_action.toggled.connect(self.toggle_venv_index)
        tools_menu.addAction(self.venv_action)
        tools_menu.addSeparator()
        
        run_action = QAction("Executar Arquivo", self)
        run_action.triggered.connect(self.run_code)
        tools_menu.addAction(run_action)
        
        languages_menu = menu_bar.addMenu("Linguagens")
        
        python_action = QAction("Python", self)
        python_action.triggered.connect(lambda: self.set_language_manually('.py'))
        languages_menu.addAction(python_action)
        
        cpp_action = QAction("C++", self)
        cpp_action.triggered.connect(lambda: self.set_language_manually('.cpp'))
        languages_menu.addAction(cpp_action)
        
        c_action = QAction("C", self)
        c_action.triggered.connect(lambda: self.set_language_manually('.c'))
        languages_menu.addAction(c_action)
        
        js_action = QAction("JavaScript", self)
        js_action.triggered.connect(lambda: self.set_language_manually('.js'))
        languages_menu.addAction(js_action)
        
        java_action = QAction("Java", self)
        java_action.triggered.connect(lambda: self.set_language_manually('.java'))
        languages_menu.addAction(java_action)


        self.theme_menu = menu_bar.addMenu("Temas")
        
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        
        for theme_name in self.theme_config.available_themes.keys():
            theme_action = QAction(theme_name.title(), self)
            theme_action.setCheckable(True)
            theme_action.setData(theme_name)
            theme_action.triggered.connect(lambda checked, t=theme_name: self.apply_theme(t))
            self.theme_group.addAction(theme_action)
            self.theme_menu.addAction(theme_action)
        
        load_theme_action = QAction("Carregar Tema Personalizado...", self)
        load_theme_action.triggered.connect(self.load_custom_theme)
        self.theme_menu.addSeparator()
        self.theme_menu.addAction(load_theme_action)
        
        help_menu = menu_bar.addMenu("Ajuda")
        
        about_action = QAction("Sobre", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def _cur(self, fn):
        editor = self.editor.get_current_editor()
        if editor:
            fn(editor)

    def select_all(self):
        self._cur(lambda e: e.select_all())

    def undo(self):
        """Desfazer no editor atual"""
        editor = self.editor.get_current_editor()
        if editor:
            editor.undo()
    
    def redo(self):
        """Refazer no editor atual"""
        editor = self.editor.get_current_editor()
        if editor:
            editor.redo()
    
    def cut(self):
        """Recortar no editor atual"""
        editor = self.editor.get_current_editor()
        if editor:
            editor.cut()
    
    def copy(self):
        """Copiar no editor atual"""
        editor = self.editor.get_current_editor()
        if editor:
            editor.copy()
    
    def paste(self):
        """Colar no editor atual"""
        editor = self.editor.get_current_editor()
        if editor:
            editor.paste()

    def load_custom_theme(self):
        """Carrega um arquivo CSS personalizado"""
        file_name, _ = QFileDialog.getOpenFileName(
            self,
            "Carregar Arquivo de Tema CSS",
            "",
            "Arquivos CSS (*.css);;Todos os Arquivos (*)"
        )
        
        if file_name:
            try:
                with open(file_name, 'r', encoding='utf-8') as f:
                    custom_css = f.read()
                
                self.setStyleSheet(custom_css)
                self.apply_editor_colors(custom_css)
                
                theme_name = Path(file_name).stem
                self.theme_config.available_themes[theme_name] = Path(file_name)
                self.theme_config.current_theme = theme_name
                
                self.statusBar().showMessage(f"Tema personalizado carregado: {theme_name}")
                
                self.update_theme_menu()
                
            except Exception as e:
                QMessageBox.critical(self, "Erro", f"Erro ao carregar tema:\n{str(e)}")
    
    def save_current_theme(self):
        """Salva o tema atual em um arquivo CSS"""
        file_name, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar Tema Atual",
            f"{self.theme_config.current_theme}.css",
            "Arquivos CSS (*.css)"
        )
        
        if file_name:
            try:
                current_css = self.styleSheet()
                with open(file_name, 'w', encoding='utf-8') as f:
                    f.write(current_css)
                
                self.statusBar().showMessage(f"Tema salvo: {file_name}")
            except Exception as e:
                QMessageBox.critical(self, "Erro", f"Erro ao salvar tema:\n{str(e)}")

    def set_language_manually(self, language_ext):
        """Define a linguagem manualmente (útil para novos arquivos)"""
        current = self.editor.get_current_editor()
        if current:
            current.set_language(language_ext)
            lang_name = self.get_language_name(language_ext)
            self.statusBar().showMessage(f"Linguagem definida para: {lang_name}")

    def get_language_name(self, language_ext):
        """Retorna o nome amigável da linguagem"""
        names = {
            '.py': 'Python',
            '.cpp': 'C++', 
            '.c': 'C',
            '.js': 'JavaScript',
            '.java': 'Java'
        }
        return names.get(language_ext, 'Texto')

    def change_work_directory(self):
        new_dir = QFileDialog.getExistingDirectory(
            self,
            "Selecionar Novo Diretório de Trabalho",
            str(self.work_root_path) if self.work_root_path else ""
        )
        
        if new_dir:
            self.work_root_path = Path(new_dir)
            if self.file_explorer:
                self.file_explorer.set_root_path(new_dir)
            intel_service().set_project_root(new_dir)
            self.statusBar().showMessage(f"Diretório alterado para: {new_dir}")
            
    def execute_file(self, file_path):
        try:
            file_ext = os.path.splitext(file_path)[1].lower()
            
            commands = {
                '.bat': f'cmd /c "{file_path}"',
                '.vbs': f'wscript "{file_path}"',
                '.sh': f'bash "{file_path}"',
                '.py': f'python "{file_path}"',
                '.cpp': f'g++ "{file_path}" -o "{file_path}.exe" && "{file_path}.exe"',
                '.c': f'gcc "{file_path}" -o "{file_path}.exe" && "{file_path}.exe"',
                '.js': f'node "{file_path}"',
                '.java': f'javac "{file_path}" && java "{os.path.splitext(file_path)[0]}"',
                '.exe': f'"{file_path}"'
            }
            
            if file_ext in commands:
                cmd = commands[file_ext]
                if self.terminal:
                    self.terminal.execute_command(cmd)
                    self.statusBar().showMessage(f"Executando: {os.path.basename(file_path)}")
                else:
                    QMessageBox.warning(self, "Aviso", "Terminal não disponível")
            else:
                QMessageBox.warning(self, "Aviso", f"Extensão {file_ext} não suportada para execução")
                
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao executar arquivo:\n{str(e)}")
            
    def run_code(self):
        """Executa o arquivo da aba atual"""
        file = self.editor.get_current_file()
        if not file:
            if self.editor.get_current_editor() is not None:
                if not self.editor.save_current_file_as():
                    return
                file = self.editor.get_current_file()
            if not file:
                self.statusBar().showMessage("Nenhum arquivo para executar")
                return
        self.save_current_file()
        file_path = Path(file)
        file_ext = file_path.suffix.lower()
        exe = f'"{file_path.with_suffix("")}.exe"'
        commands = {
            '.py': f'python "{file_path}"',
            '.pyw': f'pythonw "{file_path}"',
            '.cpp': f'g++ "{file_path}" -o {exe} && {exe}',
            '.c': f'gcc "{file_path}" -o {exe} && {exe}',
            '.js': f'node "{file_path}"',
            '.java': f'javac "{file_path}" && java "{file_path.with_suffix("")}"',
        }
        if file_ext not in commands:
            self.statusBar().showMessage(f"Arquivo {file_ext} não suportado para execução")
        elif self.terminal:
            self.terminal.execute_command(commands[file_ext])
            self.statusBar().showMessage(f"Executando: {file_path.name}")
        else:
            self.statusBar().showMessage("Terminal não disponível para execução")

    def save_file_as(self):
        """Salva o arquivo atual com novo nome"""
        if self.editor.save_current_file_as():
            self.update_window_title()
            self.statusBar().showMessage("Arquivo salvo com sucesso")
        else:
            self.statusBar().showMessage("Operação de salvar cancelada")

    def open_file_dialog(self):
        """Abre diálogo para selecionar arquivo"""
        file_name, _ = QFileDialog.getOpenFileName(
            self, "Abrir arquivo", str(self.work_root_path or ""), self.editor.get_supported_file_types())
        if file_name:
            self.open_file_in_editor(file_name)

    def show_about(self):
        """Mostra diálogo Sobre"""
        QMessageBox.about(self, "Sobre Kingdom IDE",
            "Kingdom IDE\n\n"
            "Suporte para:\n"
            "• Python (.py)\n"
            "• C++ (.cpp, .h, .hpp)\n" 
            "• C (.c)\n"
            "• JavaScript (.js, .ts)\n"
            "• Java (.java)\n\n"
            "Recursos:\n"
            "• Syntax highlighting\n"
            "• Numeração de linhas\n"
            "• Auto-indentação\n"
            "• Terminal integrado\n"
            "• Explorador de arquivos"
        )
    
    def closeEvent(self, event):
        if self.editor.has_unsaved_changes():
            reply = QMessageBox.question(
                self, "Alterações não salvas",
                "Existem arquivos com alterações não salvas. Deseja salvar tudo antes de sair?",
                QMessageBox.StandardButton.SaveAll | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel)
            if reply == QMessageBox.StandardButton.Cancel or \
                    (reply == QMessageBox.StandardButton.SaveAll and not self.editor.save_all_files()):
                event.ignore()
                return
        settings = QSettings("KingdomIDE", "Layout")
        
        if hasattr(self, 'editor_dock') and self.editor_dock:
            settings.setValue("editor_width", self.editor_dock.width())
        if hasattr(self, 'file_explorer') and self.file_explorer:
            settings.setValue("explorer_width", self.file_explorer.width())
        if hasattr(self, 'discord') and self.discord:
            self.discord.stop()
        
        settings.setValue("window_state", self.saveState())
        settings.setValue("geometry", self.saveGeometry())
        
        super().closeEvent(event)
        
    def create_editor_dock(self):
        # Use TabbedEditor em vez de MultiLanguageEditor
        self.editor = TabbedEditor()
        
        # Conecte os novos sinais
        self.editor.file_opened.connect(self.on_file_opened)
        self.editor.file_saved.connect(self.on_file_saved)
        self.editor.current_file_changed.connect(self.on_current_file_changed)
        self.editor.modification_changed.connect(self.on_modification_changed)
        
        self.editor_dock = QDockWidget("Editor", self)
        self.editor_dock.setWidget(self.editor)
        self.editor_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
    
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.editor_dock)
        self.apply_editor_colors()
    
    def update_discord_presence(self, file_path=None):
        if not hasattr(self, 'discord') or not self.discord:
            return
        if file_path:
            file_name = os.path.basename(file_path)
            details = f"Editing {file_name}"
        else:
            details = "Editando código"
        
        workspace = self.work_root_path.name if self.work_root_path else "Kingdom IDE"
        
        self.discord.update(
            details=details,
            state=f"Workspace: {workspace}",
            large_image="kingdom_logo",          # 对应 Developer Portal 里的 Asset Key
            large_text="Kingdom IDE"
        )
    
    def on_file_opened(self, file_path):
        self.statusBar().showMessage(f"Arquivo aberto: {file_path}")
        self.update_window_title()
        self.update_discord_presence(file_path)
    
    def on_file_saved(self, file_path):
        self.statusBar().showMessage(f"Arquivo salvo: {file_path}")
        self.update_window_title()
        self.update_discord_presence(file_path)
    
    def on_current_file_changed(self, file_path):
        self.update_window_title()
        self.update_discord_presence(file_path)
    
    def on_modification_changed(self, modified):
        """Chamado quando o estado de modificação muda"""
        self.update_window_title()
    
    def update_window_title(self):
        """Atualiza o título da janela"""
        current_file = self.editor.get_current_file()
        if current_file:
            file_name = os.path.basename(current_file)
            title = f"Kingdom IDE - {file_name}"
            
            # Verifica se há modificações não salvas
            if self.editor.has_unsaved_changes():
                title += " *"
                
            self.setWindowTitle(title)
        else:
            self.setWindowTitle("Kingdom IDE - Multi-Linguagem")
    
    def open_file_in_editor(self, file_path):
        """Abre arquivo no editor com abas"""
        try:
            success = self.editor.open_file(file_path)
            if success:
                self.statusBar().showMessage(f"Arquivo aberto: {file_path}")
            else:
                self.statusBar().showMessage(f"Erro ao abrir arquivo: {file_path}")
        except Exception as e:
            self.statusBar().showMessage(f"Erro ao abrir arquivo: {str(e)}")
    
    def save_current_file(self):
        """Salva o arquivo atual"""
        if hasattr(self, 'editor') and self.editor:
            success = self.editor.save_current_file()
            if success:
                self.statusBar().showMessage("Arquivo salvo com sucesso")
            else:
                self.statusBar().showMessage("Erro ao salvar arquivo")
    
    def new_file(self):
        """Cria novo arquivo em nova aba"""
        self.editor.create_new_tab()
        self.statusBar().showMessage("Novo arquivo criado")
    