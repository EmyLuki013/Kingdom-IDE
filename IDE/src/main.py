import sys
import ctypes
import argparse
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon

from app import KingdomIDE

def parse_arguments():
    parser = argparse.ArgumentParser(description='Kingdom IDE')
    parser.add_argument('project', nargs='?', default=None, help='Project directory path')
    return parser.parse_args()

def get_icon_path():
    if getattr(sys, 'frozen', False):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parent.parent.parent
    return base / "icon.ico"

def main():
    myappid = 'thrillerempress.kingdom_ide'
    if sys.platform == 'win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    args = parse_arguments()
    
    app = QApplication(sys.argv)
    
    icon_path = get_icon_path()
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    else:
        print(f"Aviso: ícone não encontrado em {icon_path}")
    
    ide = KingdomIDE(args.project)
    ide.showMaximized()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()