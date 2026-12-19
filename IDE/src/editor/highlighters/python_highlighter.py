# python_highlighter.py - realce de sintaxe Python no estilo VSCode (Dark+/Light+)
from PySide6.QtCore import QTimer
from PySide6.QtGui import QSyntaxHighlighter, QTextCharFormat, QColor

from ..editor_theme import build_colors
from ..python_lexer import lex_line, classify, build_symbols, Symbols


class PythonHighlighter(QSyntaxHighlighter):
    def __init__(self, document, colors=None):
        super().__init__(document)
        self.symbols = Symbols()
        self._formats = {}
        self.set_colors(colors or build_colors())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self.reanalyze_document)
        document.contentsChanged.connect(self._schedule)
        self.symbols = build_symbols(document.toPlainText())

    # --- API compatível com a versão anterior
    def reanalyze_document(self):
        new = build_symbols(self.document().toPlainText(), self.symbols)
        if new.key() != self.symbols.key():
            self.symbols = new
            self.rehighlight()

    def _schedule(self):
        self._timer.start()

    def set_colors(self, colors):
        self._formats = {}
        for kind, hexcolor in colors.tokens.items():
            f = QTextCharFormat()
            f.setForeground(QColor(hexcolor))
            self._formats[kind] = f
        self._formats["op"] = None
        self._formats["ident"] = None
        if self.document():
            self.rehighlight()

    def dispose(self):
        self._timer.stop()
        try:
            self.document().contentsChanged.disconnect(self._schedule)
        except Exception:
            pass
        self.setDocument(None)
        self.deleteLater()

    def highlightBlock(self, text):
        state = self.previousBlockState()
        if state < 0:
            state = 0
        toks, end_state, _ = lex_line(text, state)
        self.setCurrentBlockState(end_state)
        if not toks:
            return
        for s, e, kind in classify(text, toks, self.symbols):
            fmt = self._formats.get(kind)
            if fmt is not None and e > s:
                self.setFormat(s, e - s, fmt)
