"""Barra de localizar / substituir (Ctrl+F / Ctrl+H)."""
from PySide6.QtCore import Qt, QEvent, QRegularExpression
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import (QWidget, QGridLayout, QLineEdit, QPushButton, QLabel, QToolButton)


class FindBar(QWidget):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        lay = QGridLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(4)
        self.find_edit = QLineEdit(placeholderText="Localizar")
        self.replace_edit = QLineEdit(placeholderText="Substituir")
        self.count = QLabel("")
        self.count.setMinimumWidth(80)
        self.btn_case = self._toggle("Aa", "Diferenciar maiúsculas/minúsculas")
        self.btn_word = self._toggle("ab", "Palavra inteira")
        self.btn_regex = self._toggle(".*", "Expressão regular")
        prev = QToolButton(text="▲", toolTip="Anterior (Shift+Enter)")
        nxt = QToolButton(text="▼", toolTip="Próximo (Enter)")
        close = QToolButton(text="✕", toolTip="Fechar (Esc)")
        self.btn_replace = QPushButton("Substituir")
        self.btn_all = QPushButton("Todos")
        lay.addWidget(self.find_edit, 0, 0)
        for i, w in enumerate((self.btn_case, self.btn_word, self.btn_regex, self.count, prev, nxt, close)):
            lay.addWidget(w, 0, i + 1)
        lay.addWidget(self.replace_edit, 1, 0)
        lay.addWidget(self.btn_replace, 1, 1, 1, 2)
        lay.addWidget(self.btn_all, 1, 3, 1, 2)
        lay.setColumnStretch(0, 1)
        self._replace_widgets = (self.replace_edit, self.btn_replace, self.btn_all)
        self.find_edit.textChanged.connect(self.update_matches)
        for b in (self.btn_case, self.btn_word, self.btn_regex):
            b.toggled.connect(self.update_matches)
        self.find_edit.returnPressed.connect(lambda: self.find_next(False))
        self.replace_edit.returnPressed.connect(self.replace_one)
        self.find_edit.installEventFilter(self)
        prev.clicked.connect(lambda: self.find_next(True))
        nxt.clicked.connect(lambda: self.find_next(False))
        close.clicked.connect(self.close_bar)
        self.btn_replace.clicked.connect(self.replace_one)
        self.btn_all.clicked.connect(self.replace_all)
        self.hide()

    @staticmethod
    def _toggle(text, tip):
        b = QToolButton(text=text, toolTip=tip)
        b.setCheckable(True)
        return b

    def eventFilter(self, obj, ev):
        if obj is self.find_edit and ev.type() == QEvent.Type.KeyPress and \
                ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.find_next(True)
            return True
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)

    # -------------------------------------------------------------- abrir
    def show_find(self, replace=False):
        sel = self.editor.textCursor().selectedText()
        if sel and "\u2029" not in sel:
            self.find_edit.setText(sel)
        for w in self._replace_widgets:
            w.setVisible(replace)
        self.show()
        (self.replace_edit if replace and self.find_edit.text() else self.find_edit).setFocus()
        self.find_edit.selectAll()
        self.update_matches()

    def close_bar(self):
        self.hide()
        self.editor.set_search_matches([])
        self.editor.setFocus()

    # ------------------------------------------------------------- busca
    def _query(self):
        text = self.find_edit.text()
        if not text:
            return None, QTextDocument.FindFlag(0)
        flags = QTextDocument.FindFlag(0)
        if self.btn_regex.isChecked():
            pat = text
            if self.btn_word.isChecked():
                pat = rf"\b(?:{pat})\b"
            opts = QRegularExpression.PatternOption.NoPatternOption
            if not self.btn_case.isChecked():
                opts = QRegularExpression.PatternOption.CaseInsensitiveOption
            rx = QRegularExpression(pat, opts)
            return (rx if rx.isValid() else None), flags
        if self.btn_case.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if self.btn_word.isChecked():
            flags |= QTextDocument.FindFlag.FindWholeWords
        return text, flags

    def _find_from(self, q, flags, pos, backwards=False):
        f = flags | (QTextDocument.FindFlag.FindBackward if backwards else QTextDocument.FindFlag(0))
        return self.editor.document().find(q, pos, f)

    def update_matches(self, *_):
        q, flags = self._query()
        spans = []
        if q is not None and self.isVisible():
            pos = 0
            while len(spans) < 3000:
                c = self._find_from(q, flags, pos)
                if c.isNull():
                    break
                if c.selectionEnd() == c.selectionStart():
                    pos = c.selectionEnd() + 1
                    continue
                spans.append((c.selectionStart(), c.selectionEnd()))
                pos = c.selectionEnd()
        cur = self.editor.textCursor()
        idx = next((i for i, (a, b) in enumerate(spans)
                    if a == cur.selectionStart() and b == cur.selectionEnd()), -1)
        self.editor.set_search_matches(spans, idx)
        self.count.setText(f"{len(spans)} resultado(s)" if spans else
                           ("Sem resultados" if self.find_edit.text() else ""))
        self._spans = spans

    def find_next(self, backwards=False):
        q, flags = self._query()
        if q is None:
            return
        cur = self.editor.textCursor()
        start = cur.selectionStart() if backwards else cur.selectionEnd()
        c = self._find_from(q, flags, start, backwards)
        if c.isNull():  # dá a volta no documento
            c = self._find_from(q, flags, self.editor.document().characterCount() - 1 if backwards else 0,
                                backwards)
        if not c.isNull():
            self.editor.folding_manager.reveal(c.blockNumber())
            self.editor.setTextCursor(c)
            self.editor.centerCursor()
            self.update_matches()

    def replace_one(self):
        q, flags = self._query()
        if q is None:
            return
        cur = self.editor.textCursor()
        if cur.hasSelection():
            sel = cur.selectedText()
            ok = (QRegularExpression(q).match(sel).hasMatch() if isinstance(q, QRegularExpression)
                  else (sel == q if self.btn_case.isChecked() else sel.lower() == q.lower()))
            if ok:
                cur.insertText(self.replace_edit.text())
        self.find_next(False)

    def replace_all(self):
        q, flags = self._query()
        if q is None:
            return
        doc = self.editor.document()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        pos, n = 0, 0
        while True:
            c = doc.find(q, pos, flags)
            if c.isNull():
                break
            if c.selectionEnd() == c.selectionStart():
                pos = c.selectionEnd() + 1
                continue
            c.insertText(self.replace_edit.text())
            pos = c.position()
            n += 1
        cur.endEditBlock()
        self.update_matches()
        self.count.setText(f"{n} substituição(ões)")
