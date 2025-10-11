import os
import json
from pathlib import Path

class ThemeConfig:
    def __init__(self):
        self.styles_dir = Path("../data/styles")
        self.current_theme = "dark"
        self.available_themes = {}
        
        self.create_default_themes()
        
        self.load_available_themes()
    
    def create_default_themes(self):
        """Cria os arquivos CSS dos temas padrão se não existirem"""
        if not self.styles_dir.exists():
            self.styles_dir.mkdir(parents=True)
        
        default_themes = {
            "dark": self.get_dark_theme_css(),
            "light": self.get_light_theme_css(),
            "blue": self.get_blue_theme_css(),
            "dark purple": self.get_purple_theme_css()
        }
        
        for theme_name, css_content in default_themes.items():
            theme_file = self.styles_dir / f"{theme_name}.css"
            if not theme_file.exists():
                try:
                    with open(theme_file, 'w', encoding='utf-8') as f:
                        f.write(css_content)
                    print(f"Tema padrão criado: {theme_name}")
                except Exception as e:
                    print(f"Erro ao criar tema {theme_name}: {e}")
    
    def load_available_themes(self):
        """Carrega todos os temas disponíveis na pasta styles"""
        self.available_themes = {}
        
        for css_file in self.styles_dir.glob("*.css"):
            theme_name = css_file.stem
            self.available_themes[theme_name] = css_file
        
        if not self.available_themes:
            print("Nenhum tema encontrado, criando temas padrão...")
            self.create_default_themes()
            self.load_available_themes()
    
    def load_theme_from_file(self, theme_name):
        """Carrega um tema de um arquivo CSS"""
        if theme_name in self.available_themes:
            theme_path = self.available_themes[theme_name]
            try:
                with open(theme_path, 'r', encoding='utf-8') as f:
                    return f.read()
            except Exception as e:
                print(f"Erro ao carregar tema {theme_name}: {e}")
                return self.get_dark_theme_css()
        
        print(f"Tema '{theme_name}' não encontrado. Usando tema escuro.")
        return self.get_dark_theme_css()
    
    def get_theme_list(self):
        """Retorna a lista de temas disponíveis"""
        return list(self.available_themes.keys())
    
    def get_dark_theme_css(self):
        """Conteúdo CSS do tema escuro"""
        return """/* Kingdom IDE - Dark Theme */
QMainWindow {
    background-color: #252526;
    color: #D4D4D4;
    font-family: 'Segoe UI', Arial, sans-serif;
}

QDockWidget {
    background: #1E1E1E;
    border: 1px solid #3F3F46;
}

QDockWidget::title {
    background: #252526;
    padding: 6px;
    text-align: left;
    color: #D4D4D4;
    font-weight: bold;
    border: none;
}

QMenuBar {
    background-color: #2D2D30;
    color: #CCCCCC;
    border: none;
    padding: 2px;
}

QMenuBar::item {
    background-color: transparent;
    padding: 6px 12px;
    border-radius: 3px;
}

QMenuBar::item:selected {
    background-color: #3E3E40;
}

QMenu {
    background-color: #2D2D30;
    color: #CCCCCC;
    border: 1px solid #3E3E40;
    padding: 4px;
}

QMenu::item {
    padding: 6px 24px 6px 24px;
    border-radius: 3px;
}

QMenu::item:selected {
    background-color: #094771;
}

QStatusBar {
    background-color: #007ACC;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

QStatusBar::item {
    border: none;
}

/* Scrollbars */
QScrollBar:vertical {
    background: #1E1E1E;
    width: 14px;
    margin: 0px;
    border: none;
}

QScrollBar::handle:vertical {
    background: #424242;
    min-height: 20px;
    border-radius: 7px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background: #4F4F4F;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    border: none;
    background: none;
}

/* Botões */
QPushButton {
    background-color: #0E639C;
    color: #FFFFFF;
    border: none;
    padding: 6px 12px;
    border-radius: 3px;
}

QPushButton:hover {
    background-color: #1177BB;
}

QPushButton:pressed {
    background-color: #0C547D;
}

/* Abas */
QTabWidget::pane {
    border: 1px solid #3F3F46;
    background-color: #1E1E1E;
}

QTabBar::tab {
    background-color: #2D2D30;
    color: #CCCCCC;
    padding: 8px 16px;
    border: 1px solid #3F3F46;
    border-bottom: none;
}

QTabBar::tab:selected {
    background-color: #1E1E1E;
    color: #FFFFFF;
    border-color: #007ACC;
}

QTabBar::tab:hover:!selected {
    background-color: #3E3E40;
}

/* Editor */
QPlainTextEdit {
    background-color: #1E1E1E;
    color: #D4D4D4;
    selection-background-color: #264F78;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12pt;
    border: none;
}

/* Terminal */
QTextEdit {
    background-color: #0C0C0C;
    color: #CCCCCC;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 10pt;
    border: 1px solid #3F3F46;
}

/* File Explorer */
QTreeView {
    background-color: #252526;
    color: #D4D4D4;
    border: none;
    outline: 0;
}

QTreeView::item {
    padding: 4px;
    border: none;
}

QTreeView::item:selected {
    background-color: #094771;
    color: #FFFFFF;
}

QTreeView::item:hover {
    background-color: #2A2D2E;
}

QPlainTextEdit {
    background-color: #1E1E1E;
    color: #D4D4D4;
    selection-background-color: #264F78;
    border: none;
}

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

QWidget {
    background-color: #1E1E1E;
    color: #D4D4D4;
}
QTextEdit {
    background-color: #1E1E1E;
    color: #D4D4D4;
    selection-background-color: #264F78;
}
QStatusBar {
    background-color: #007ACC;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

/* Scrollbars - Dark Theme */
QScrollBar:vertical {
    background: #2D2D30;
    width: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:vertical {
    background: #5A5A5A;
    min-height: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:vertical:hover {
    background: #6E6E6E;
}
QScrollBar::handle:vertical:pressed {
    background: #8A8A8A;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}

QScrollBar:horizontal {
    background: #2D2D30;
    height: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:horizontal {
    background: #5A5A5A;
    min-width: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:horizontal:hover {
    background: #6E6E6E;
}
QScrollBar::handle:horizontal:pressed {
    background: #8A8A8A;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
}

QTabWidget::pane {
    border: 1px solid #3F3F46;
    background-color: #1E1E1E;
}
QTabBar::tab {
    background-color: #2D2D30;
    color: #CCCCCC;
    padding: 8px 16px;
    border: 1px solid #3F3F46;
    border-bottom: none;
    margin-right: 1px;
}
QTabBar::tab:selected {
    background-color: #1E1E1E;
    color: #FFFFFF;
    border-color: #007ACC;
}
QTabBar::tab:hover:!selected {
    background-color: #3E3E40;
}
QTabBar::close-button {
    image: url(close.png);
    subcontrol-position: right;
}
QTabBar::close-button:hover {
    background-color: #E81123;
}
"""
    
    def get_light_theme_css(self):
        """Conteúdo CSS do tema claro"""
        return """/* Kingdom IDE - Light Theme */
QMainWindow {
    background-color: #FFFFFF;
    color: #333333;
    font-family: 'Segoe UI', Arial, sans-serif;
}

QDockWidget {
    background: #F5F5F5;
    border: 1px solid #CCCCCC;
}

QDockWidget::title {
    background: #E8E8E8;
    padding: 6px;
    text-align: left;
    color: #333333;
    font-weight: bold;
    border: none;
}

QMenuBar {
    background-color: #F0F0F0;
    color: #333333;
    border: none;
    padding: 2px;
}

QMenuBar::item {
    background-color: transparent;
    padding: 6px 12px;
    border-radius: 3px;
}

QMenuBar::item:selected {
    background-color: #D0D0D0;
}

QMenu {
    background-color: #FFFFFF;
    color: #333333;
    border: 1px solid #CCCCCC;
    padding: 4px;
}

QMenu::item {
    padding: 6px 24px 6px 24px;
    border-radius: 3px;
}

QMenu::item:selected {
    background-color: #0078D4;
    color: #FFFFFF;
}

QStatusBar {
    background-color: #0078D4;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

QPlainTextEdit {
    background-color: #FFFFFF;
    color: #333333;
    selection-background-color: #B2D7FF;
    border: none;
}

QScrollBar:vertical {
    background: #F5F5F5;
    width: 12px;
    margin: 0px;
    border: none;
}
QScrollBar::handle:vertical {
    background: #C0C0C0;
    min-height: 20px;
    border-radius: 6px;
}
QScrollBar::handle:vertical:hover {
    background: #A0A0A0;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QTreeView {
    background-color: #FFFFFF;
    color: #333333;
    border: 1px solid #E0E0E0;
    alternate-background-color: #F8F8F8;
}
QTreeView::item:hover {
    background-color: #F0F0F0;
}
QTreeView::item:selected {
    background-color: #0078D4;
    color: #FFFFFF;
}

QWidget {
    background-color: #FFFFFF;
    color: #333333;
}
QTextEdit {
    background-color: #FFFFFF;
    color: #333333;
    selection-background-color: #B2D7FF;
}
QStatusBar {
    background-color: #0078D4;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

QTextEdit {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12pt;
    background-color: #FFFFFF;
    color: #333333;
    selection-background-color: #B2D7FF;
}

QPlainTextEdit {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12pt;
    background-color: #FFFFFF;
    color: #333333;
    selection-background-color: #B2D7FF;
}

/* Scrollbars - Light Theme */
QScrollBar:vertical {
    background: #F0F0F0;
    width: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:vertical {
    background: #C0C0C0;
    min-height: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:vertical:hover {
    background: #A8A8A8;
}
QScrollBar::handle:vertical:pressed {
    background: #909090;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}

QScrollBar:horizontal {
    background: #F0F0F0;
    height: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:horizontal {
    background: #C0C0C0;
    min-width: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:horizontal:hover {
    background: #A8A8A8;
}
QScrollBar::handle:horizontal:pressed {
    background: #909090;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
}

QTabWidget::pane {
    border: 1px solid #CCCCCC;
    background-color: #FFFFFF;
}
QTabBar::tab {
    background-color: #F0F0F0;
    color: #333333;
    padding: 8px 16px;
    border: 1px solid #CCCCCC;
    border-bottom: none;
    margin-right: 1px;
}
QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #000000;
    border-color: #0078D4;
}
QTabBar::tab:hover:!selected {
    background-color: #E0E0E0;
}
QTabBar::close-button {
    image: url(close_light.png);
    subcontrol-position: right;
}
QTabBar::close-button:hover {
    background-color: #E81123;
}
"""
    
    def get_blue_theme_css(self):
        """Conteúdo CSS do tema azul"""
        return """/* Kingdom IDE - Blue Theme */
QMainWindow {
    background-color: #1C2B45;
    color: #E1E7F6;
    font-family: 'Segoe UI', Arial, sans-serif;
}

QDockWidget {
    background: #152238;
    border: 1px solid #2A4365;
}

QDockWidget::title {
    background: #1C2B45;
    padding: 6px;
    text-align: left;
    color: #E1E7F6;
    font-weight: bold;
    border: none;
}

QMenuBar {
    background-color: #233B5E;
    color: #E1E7F6;
    border: none;
    padding: 2px;
}

QMenuBar::item {
    background-color: transparent;
    padding: 6px 12px;
    border-radius: 3px;
}

QMenuBar::item:selected {
    background-color: #2A4A75;
}

QMenu {
    background-color: #233B5E;
    color: #E1E7F6;
    border: 1px solid #2A4365;
    padding: 4px;
}

QMenu::item {
    padding: 6px 24px 6px 24px;
    border-radius: 3px;
}

QMenu::item:selected {
    background-color: #3A6BB0;
}

QStatusBar {
    background-color: #3A6BB0;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

QPlainTextEdit {
    background-color: #152238;
    color: #E1E7F6;
    selection-background-color: #2A5C8A;
    border: none;
}

QScrollBar:vertical {
    background: #1C2B45;
    width: 12px;
    margin: 0px;
    border: none;
}
QScrollBar::handle:vertical {
    background: #2A4365;
    min-height: 20px;
    border-radius: 6px;
}
QScrollBar::handle:vertical:hover {
    background: #3A5385;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QTreeView {
    background-color: #1C2B45;
    color: #E1E7F6;
    border: 1px solid #152238;
    alternate-background-color: #233B5E;
}
QTreeView::item:hover {
    background-color: #2A4365;
}
QTreeView::item:selected {
    background-color: #3A6BB0;
    color: #FFFFFF;
}

QWidget {
    background-color: #1C2B45;
    color: #E1E7F6;
}
QTextEdit {
    background-color: #152238;
    color: #E1E7F6;
    selection-background-color: #2A5C8A;
}
QStatusBar {
    background-color: #3A6BB0;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

QTextEdit {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12pt;
    background-color: #1E3A5F;
    color: #E8F4FF;
    selection-background-color: #3A7BC8;
}

QPlainTextEdit {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12pt;
    background-color: #1E3A5F;
    color: #E8F4FF;
    selection-background-color: #3A7BC8;
}

/* Scrollbars - Blue Theme */
QScrollBar:vertical {
    background: #2A4365;
    width: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:vertical {
    background: #4A76B4;
    min-height: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:vertical:hover {
    background: #5A86C4;
}
QScrollBar::handle:vertical:pressed {
    background: #6A96D4;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}

QScrollBar:horizontal {
    background: #2A4365;
    height: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:horizontal {
    background: #4A76B4;
    min-width: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:horizontal:hover {
    background: #5A86C4;
}
QScrollBar::handle:horizontal:pressed {
    background: #6A96D4;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
}

QTabWidget::pane {
    border: 1px solid #2A4365;
    background-color: #152238;
}
QTabBar::tab {
    background-color: #1C2B45;
    color: #E1E7F6;
    padding: 8px 16px;
    border: 1px solid #2A4365;
    border-bottom: none;
    margin-right: 1px;
}
QTabBar::tab:selected {
    background-color: #152238;
    color: #FFFFFF;
    border-color: #3A6BB0;
}
QTabBar::tab:hover:!selected {
    background-color: #2A4365;
}
QTabBar::close-button {
    image: url(close_blue.png);
    subcontrol-position: right;
}
QTabBar::close-button:hover {
    background-color: #E81123;
}
"""

    def get_purple_theme_css(self):
        """Conteúdo CSS do tema purple"""
        return """/* Kingdom IDE - Purple Dark Theme */
        QMainWindow {
    background-color: #1E1A2E;
    color: #E6E0FF;
    font-family: 'Segoe UI', Arial, sans-serif;
}

QDockWidget {
    background: #161227;
    border: 1px solid #3A2D5C;
}

QDockWidget::title {
    background: #1E1A2E;
    padding: 6px;
    text-align: left;
    color: #E6E0FF;
    font-weight: bold;
    border: none;
}

QMenuBar {
    background-color: #2A2342;
    color: #D4CCFF;
    border: none;
    padding: 2px;
}

QMenuBar::item {
    background-color: transparent;
    padding: 6px 12px;
    border-radius: 3px;
}

QMenuBar::item:selected {
    background-color: #3D3361;
}

QMenu {
    background-color: #2A2342;
    color: #D4CCFF;
    border: 1px solid #3A2D5C;
    padding: 4px;
}

QMenu::item {
    padding: 6px 24px 6px 24px;
    border-radius: 3px;
}

QMenu::item:selected {
    background-color: #6D3BB3;
}

QStatusBar {
    background-color: #8B5CF6;
    color: #FFFFFF;
    padding: 0px;
    margin: 0px;
}

QStatusBar::item {
    border: none;
}

/* Botões */
QPushButton {
    background-color: #7C3AED;
    color: #FFFFFF;
    border: none;
    padding: 6px 12px;
    border-radius: 3px;
}

QPushButton:hover {
    background-color: #8B5CF6;
}

QPushButton:pressed {
    background-color: #6D28D9;
}

/* Abas */
QTabWidget::pane {
    border: 1px solid #3A2D5C;
    background-color: #161227;
}

QTabBar::tab {
    background-color: #2A2342;
    color: #D4CCFF;
    padding: 8px 16px;
    border: 1px solid #3A2D5C;
    border-bottom: none;
}

QTabBar::tab:selected {
    background-color: #161227;
    color: #FFFFFF;
    border-color: #8B5CF6;
}

QTabBar::tab:hover:!selected {
    background-color: #3D3361;
}

/* Editor */
QPlainTextEdit {
    background-color: #161227;
    color: #E6E0FF;
    selection-background-color: #6D3BB3;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12pt;
    border: none;
}

/* Terminal */
QTextEdit {
    background-color: #0F0B1D;
    color: #C4B5FD;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 10pt;
    border: 1px solid #3A2D5C;
}

/* File Explorer */
QTreeView {
    background-color: #1E1A2E;
    color: #E6E0FF;
    border: none;
    outline: 0;
}

QTreeView::item {
    padding: 4px;
    border: none;
}

QTreeView::item:selected {
    background-color: #6D3BB3;
    color: #FFFFFF;
}

QTreeView::item:hover {
    background-color: #2A2342;
}

QTextEdit {
    background-color: #161227;
    color: #E6E0FF;
    selection-background-color: #6D3BB3;
}

/* Scrollbars - Purple Theme */
QScrollBar:vertical {
    background: #2A2342;
    width: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:vertical {
    background: #5D4B8B;
    min-height: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:vertical:hover {
    background: #6D5B9B;
}
QScrollBar::handle:vertical:pressed {
    background: #7D6BAB;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}

QScrollBar:horizontal {
    background: #2A2342;
    height: 14px;
    margin: 0px;
    border: none;
    border-radius: 7px;
}
QScrollBar::handle:horizontal {
    background: #5D4B8B;
    min-width: 30px;
    border-radius: 7px;
    margin: 2px;
}
QScrollBar::handle:horizontal:hover {
    background: #6D5B9B;
}
QScrollBar::handle:horizontal:pressed {
    background: #7D6BAB;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
}

QWidget {
    background-color: #161227;
    color: #E6E0FF;
}

QTabWidget::pane {
    border: 1px solid #3A2D5C;
    background-color: #161227;
}
QTabBar::tab {
    background-color: #2A2342;
    color: #D4CCFF;
    padding: 8px 16px;
    border: 1px solid #3A2D5C;
    border-bottom: none;
    margin-right: 1px;
}
QTabBar::tab:selected {
    background-color: #161227;
    color: #FFFFFF;
    border-color: #8B5CF6;
}
QTabBar::tab:hover:!selected {
    background-color: #3D3361;
}
QTabBar::close-button {
    image: url(close_purple.png);
    subcontrol-position: right;
}
QTabBar::close-button:hover {
    background-color: #E81123;
}
"""

    def add_custom_theme(self, file_path):
        """Adiciona um tema personalizado à lista de temas disponíveis"""
        theme_path = Path(file_path)
        if theme_path.exists() and theme_path.suffix.lower() == '.css':
            theme_name = theme_path.stem
            self.available_themes[theme_name] = theme_path
            return True
        return False

    def reload_themes(self):
        """Recarrega todos os temas do diretório"""
        self.load_available_themes()