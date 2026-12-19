from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget, QVBoxLayout, QFileDialog, QStatusBar, QLabel, QInputDialog
import os

from editor.code_editor import CodeEditor
from editor.find_bar import FindBar

FILE_FILTERS = ("Arquivos Python (*.py *.pyw);;Arquivos C++ (*.cpp *.cc *.cxx *.h *.hpp);;"
                "Arquivos C (*.c);;Arquivos JavaScript (*.js *.jsx *.ts *.tsx);;"
                "Arquivos Java (*.java);;Todos os Arquivos (*)")


def decode_bytes(raw):
    """Retorna (texto, encoding). Tenta UTF-8 primeiro, depois chardet e cp1252."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if not raw:
        return "", "utf-8"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    candidates = []
    try:
        import chardet
        det = chardet.detect(raw)
        if det.get("encoding") and (det.get("confidence") or 0) > 0.9:
            candidates.append(det["encoding"])
    except Exception:
        pass
    candidates += ["cp1252", "latin-1"]
    for enc in candidates:
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


class MultiLanguageEditor(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.editor = CodeEditor()
        layout.addWidget(self.editor)
        self.find_bar = FindBar(self.editor)
        layout.addWidget(self.find_bar)

        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        layout.addWidget(self.status_bar)
        self.status_bar.showMessage("Pronto")
        self.diag_label = QLabel("")
        self.diag_label.setStyleSheet("color:#F14C4C;")
        self.pos_label = QLabel("Ln 1, Col 1")
        self.lang_label = QLabel("Python")
        self.enc_label = QLabel("UTF-8")
        for w in (self.diag_label, self.pos_label, QLabel("Espaços: 4"), self.enc_label, self.lang_label):
            self.status_bar.addPermanentWidget(w)
        self.editor.cursor_info_changed.connect(lambda l, c: self.pos_label.setText(f"Ln {l}, Col {c}"))
        self.editor.diagnostics_changed.connect(self.diag_label.setText)

        self.current_file = None
        self.encoding = "utf-8"
        self.eol = "\n"
        self.set_language(".py")   # novo arquivo começa como Python

        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        for seq, fn in (("Ctrl+F", lambda: self.find_bar.show_find(False)),
                        ("Ctrl+H", lambda: self.find_bar.show_find(True)),
                        ("Ctrl+G", self.goto_line_dialog),
                        ("F3", lambda: self.find_bar.find_next(False)),
                        ("Shift+F3", lambda: self.find_bar.find_next(True))):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(ctx)
            sc.activated.connect(fn)

    # ------------------------------------------------------------- helpers
    @property
    def is_modified(self):
        return self.editor.document().isModified()

    def set_language(self, ext):
        self.editor.set_language(ext)
        names = self.editor.get_supported_languages()
        self.lang_label.setText(names.get((ext or "").lower(), "Texto"))

    def goto_line_dialog(self):
        n, ok = QInputDialog.getInt(self, "Ir para a linha", "Linha:", self.editor.textCursor().blockNumber() + 1,
                                    1, max(1, self.editor.blockCount()))
        if ok:
            self.editor.goto_line(n)

    def update_title(self, modified=False):
        title = os.path.basename(self.current_file) if self.current_file else "Sem título"
        self.setWindowTitle(title + (" *" if modified else ""))

    # ------------------------------------------------------ edição (menus)
    def undo(self): self.editor.undo()
    def redo(self): self.editor.redo()
    def cut(self): self.editor.cut()
    def copy(self): self.editor.copy()
    def paste(self): self.editor.paste()
    def select_all(self): self.editor.selectAll()

    def clear(self):
        self.editor.clear()
        self.current_file = None
        self.editor.file_path = None
        self.set_language(".py")
        self.editor.document().setModified(False)
        self.status_bar.showMessage("Editor limpo")
        self.update_title()

    # ---------------------------------------------------------- arquivos
    def detect_file_encoding(self, file_path):
        with open(file_path, "rb") as f:
            return decode_bytes(f.read())[1]

    def fix_encoding_issues(self, text):  # mantido por compatibilidade
        return text

    def open_file(self, file_name):
        try:
            with open(file_name, "rb") as f:
                raw = f.read()
            text, enc = decode_bytes(raw)
            self.eol = "\r\n" if b"\r\n" in raw else "\n"
            self.encoding = enc
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            self.current_file = file_name
            self.editor.file_path = file_name
            self.editor.setPlainText(text)
            ext = self.editor.detect_language_from_filename(file_name)
            self.set_language(ext)
            self.enc_label.setText(enc.upper().replace("-SIG", " com BOM"))
            self.editor.document().setModified(False)
            self.editor.moveCursor(self.editor.textCursor().MoveOperation.Start)
            self.status_bar.showMessage(f"Arquivo aberto: {file_name}")
            self.update_title()
            return True
        except Exception as e:
            self.status_bar.showMessage(f"Erro ao abrir: {e}")
            self.last_error = str(e)
            return False

    def save_file(self):
        if not self.current_file:
            return self.save_file_as()
        text = self.editor.toPlainText().replace("\n", self.eol)
        try:
            try:
                data = text.encode(self.encoding)
            except (UnicodeEncodeError, LookupError):
                self.encoding = "utf-8"
                self.enc_label.setText("UTF-8")
                data = text.encode("utf-8")
            if self.encoding == "utf-8-sig":
                data = b"\xef\xbb\xbf" + text.encode("utf-8")
            with open(self.current_file, "wb") as f:
                f.write(data)
            self.editor.document().setModified(False)
            self.status_bar.showMessage(f"Arquivo salvo: {self.current_file}")
            self.update_title()
            return True
        except Exception as e:
            self.status_bar.showMessage(f"Erro ao salvar: {e}")
            return False

    def save_file_as(self):
        file_name, _ = QFileDialog.getSaveFileName(self, "Salvar Arquivo", self.current_file or "", FILE_FILTERS)
        if not file_name:
            return False
        self.editor.release_index_buffer()
        self.current_file = file_name
        self.editor.file_path = file_name
        self.set_language(self.editor.detect_language_from_filename(file_name))
        self.editor.document().setModified(True)      # força reindexar o novo arquivo ao salvar
        return self.save_file()

    def get_supported_file_types(self):
        return FILE_FILTERS
