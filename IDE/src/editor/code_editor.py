import ast
import os
import re

from PySide6.QtCore import Qt, QTimer, QSize, QRect, QPoint, Signal
from PySide6.QtGui import (QFont, QColor, QPainter, QTextCursor, QTextFormat, QPolygon,
                           QTextCharFormat, QFontMetrics)
from PySide6.QtWidgets import QWidget, QPlainTextEdit, QTextEdit

from .highlighters.python_highlighter import PythonHighlighter
from .highlighters.cpp_highlighter import CppHighlighter
from .highlighters.javascript_highlighter import JavaScriptHighlighter
from .highlighters.java_highlighter import JavaHighlighter
from .highlighters.c_highlighter import CHighlighter

from .code_folding import CodeFoldingManager
from .code_suggestion import CodeSuggestionPopup, SignatureTip
from .editor_theme import build_colors
from .python_intel import Completion, intel_service
from .python_lexer import lex_line
from .project_index import parse_tolerant

INDENT = "    "
OPEN = {"(": ")", "[": "]", "{": "}"}
CLOSE = {v: k for k, v in OPEN.items()}
QUOTES = ('"', "'")
PY_EXTS = (".py", ".pyw")
WORD = re.compile(r"[A-Za-z_0-9]")
DEDENT_RULES = {  # palavra -> quais cabeçalhos ela pode continuar
    "else": ("if", "elif", "for", "while", "try", "except"),
    "elif": ("if", "elif"),
    "except": ("try", "except"),
    "finally": ("try", "except", "else"),
}


def _leading_ws(text):
    return text[:len(text) - len(text.lstrip(" \t"))]


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setMouseTracking(True)

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor.gutter_clicked(int(event.position().y()), int(event.position().x()))
        event.accept()


class CodeEditor(QPlainTextEdit):
    diagnostics_changed = Signal(str)
    cursor_info_changed = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.colors = build_colors()
        self._font_pt = 12
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setInputMethodHints(Qt.InputMethodHint.ImhNoPredictiveText)
        self.setCursorWidth(2)

        self.highlighters = {
            ".py": PythonHighlighter, ".pyw": PythonHighlighter,
            ".cpp": CppHighlighter, ".cc": CppHighlighter, ".cxx": CppHighlighter,
            ".h": CppHighlighter, ".hpp": CppHighlighter,
            ".c": CHighlighter,
            ".js": JavaScriptHighlighter, ".jsx": JavaScriptHighlighter,
            ".ts": JavaScriptHighlighter, ".tsx": JavaScriptHighlighter,
            ".java": JavaHighlighter,
        }
        self.current_highlighter = None
        self.current_language = None
        self.file_path = None
        self.suggestion_enabled = True
        self._extra = {"line": [], "bracket": [], "errors": [], "search": []}
        self._diagnostics = []

        self.line_number_area = LineNumberArea(self)
        self.folding_manager = CodeFoldingManager(self)
        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self.verticalScrollBar().valueChanged.connect(lambda *_: self._hide_popups())

        # autocomplete
        self.suggestion_popup = CodeSuggestionPopup(self)
        self.suggestion_popup.accepted.connect(self._accept_completion)
        self.signature_tip = SignatureTip(self)
        self._comp_anchor = 0
        self._comp_items = []
        self._comp_req = 0
        self._sig_req = 0
        self._comp_timer = QTimer(self)
        self._comp_timer.setSingleShot(True)
        self._comp_timer.setInterval(60)
        self._comp_timer.timeout.connect(self._request_completion)
        self._sig_timer = QTimer(self)
        self._sig_timer.setSingleShot(True)
        self._sig_timer.setInterval(120)
        self._sig_timer.timeout.connect(self._request_signature)
        self._service = None  # criado sob demanda (só para Python)
        self._comp_hints = False
        self._comp_only_hints = False

        # mantém o índice do projeto em dia com o que está sendo digitado / salvo
        self._dirty_since_open = False
        self._index_timer = QTimer(self)
        self._index_timer.setSingleShot(True)
        self._index_timer.setInterval(900)
        self._index_timer.timeout.connect(self._push_buffer)
        self.document().contentsChanged.connect(lambda: self._index_timer.start()
                                                if self.is_python and self.file_path
                                                and self.document().isModified() else None)
        self.document().modificationChanged.connect(self._on_modification_changed)
        # pré-carrega (sob demanda, em segundo plano) os pacotes do venv que o arquivo importa
        self._prefetch_timer = QTimer(self)
        self._prefetch_timer.setSingleShot(True)
        self._prefetch_timer.setInterval(1200)
        self._prefetch_timer.timeout.connect(self._prefetch_imports)
        self.document().contentsChanged.connect(lambda: self._prefetch_timer.start()
                                                if self.is_python and self.file_path else None)

        # diagnósticos de sintaxe
        self._diag_timer = QTimer(self)
        self._diag_timer.setSingleShot(True)
        self._diag_timer.setInterval(700)
        self._diag_timer.timeout.connect(self._run_diagnostics)
        self.document().contentsChanged.connect(lambda: self._diag_timer.start())

        self.apply_font()
        self._update_current_line()

    # ============================================================ propriedades
    @property
    def is_python(self):
        return self.current_language in PY_EXTS

    @property
    def _is_modified(self):  # compatibilidade
        return self.document().isModified()

    @property
    def comment_prefix(self):
        return "# " if self.is_python else "// "

    # ================================================================= fonte
    def apply_font(self):
        self.setStyleSheet(f"QPlainTextEdit {{ font-size: {self._font_pt}pt; }}")
        self.setTabStopDistance(4 * QFontMetrics(self.font()).horizontalAdvance(" "))
        self.update_line_number_area_width()

    def zoom(self, delta):
        self._font_pt = max(7, min(40, self._font_pt + delta))
        self.apply_font()

    def reset_zoom(self):
        self._font_pt = 12
        self.apply_font()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
            return
        super().wheelEvent(e)

    # ================================================================ cores
    def set_editor_colors(self, colors):
        self.colors = colors
        self.suggestion_popup.set_colors(colors)
        self.signature_tip.set_colors(colors)
        if self.current_highlighter is not None and hasattr(self.current_highlighter, "set_colors"):
            self.current_highlighter.set_colors(colors)
        self._update_current_line()
        self._rebuild_extra()
        self.line_number_area.update()
        self.viewport().update()

    # ============================================================== linguagem
    def set_language(self, file_extension):
        ext = (file_extension or "").lower()
        if self.current_highlighter is not None:
            if hasattr(self.current_highlighter, "dispose"):
                self.current_highlighter.dispose()
            else:
                self.current_highlighter.setDocument(None)
            self.current_highlighter = None
        cls = self.highlighters.get(ext)
        if cls:
            self.current_highlighter = cls(self.document())
            self.current_language = ext
            if hasattr(self.current_highlighter, "set_colors"):
                self.current_highlighter.set_colors(self.colors)
        else:
            self.current_language = None
        self.folding_manager.detect_language()
        self._run_diagnostics()

    def get_supported_languages(self):
        ext = {}
        for e, h in self.highlighters.items():
            ext.setdefault(e, h.__name__.replace("Highlighter", ""))
        return ext

    def detect_language_from_filename(self, filename):
        if not filename:
            return None
        return os.path.splitext(filename)[1].lower()

    # ============================================================ índice
    def _push_buffer(self):
        if self.is_python and self.file_path and self.document().isModified():
            self._ensure_service().update_buffer(self.file_path, self.toPlainText())

    def _prefetch_imports(self):
        if self.is_python and self.file_path:
            self._ensure_service().prefetch(self.toPlainText())

    def _on_modification_changed(self, modified):
        if modified:
            self._dirty_since_open = True
        elif self._dirty_since_open:
            self._dirty_since_open = False
            self._index_timer.stop()
            if self.is_python and self.file_path:
                self._ensure_service().update_file(self.file_path)

    def release_index_buffer(self, path=None):
        """Chamado ao fechar a aba / trocar o caminho: volta a usar o arquivo em disco."""
        path = path or self.file_path
        self._index_timer.stop()
        if self._service is not None and path and self._dirty_since_open:
            self._service.release_buffer(path)
        self._dirty_since_open = False

    # ======================================================= número de linhas
    def line_number_area_width(self):
        digits = len(str(max(1, self.blockCount())))
        return 34 + self.fontMetrics().horizontalAdvance("9") * max(3, digits)

    def update_line_number_area_width(self, *_):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)
        self.line_number_area.update()

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.line_number_area.setGeometry(QRect(cr.left(), cr.top(),
                                                self.line_number_area_width(), cr.height()))

    def line_number_area_paint_event(self, event):
        p = QPainter(self.line_number_area)
        c = self.colors
        p.fillRect(event.rect(), c.bg)
        p.setFont(self.font())
        fm = self.fontMetrics()
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()
        cur_line = self.textCursor().blockNumber()
        fold = self.folding_manager
        w = self.line_number_area.width()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                p.setPen(c.gutter_active if num == cur_line else c.gutter_fg)
                p.drawText(QRect(0, int(top), w - 22, fm.height()),
                           Qt.AlignmentFlag.AlignRight, str(num + 1))
                if num in fold.foldable:
                    cx, cy = w - 11, int(top) + fm.height() // 2
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(c.gutter_fg)
                    if fold.is_folded(num):   # ▸
                        p.drawPolygon(QPolygon([QPoint(cx - 2, cy - 4), QPoint(cx - 2, cy + 4),
                                                QPoint(cx + 3, cy)]))
                    else:                     # ▾
                        p.drawPolygon(QPolygon([QPoint(cx - 4, cy - 2), QPoint(cx + 4, cy - 2),
                                                QPoint(cx, cy + 3)]))
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            num += 1
        p.end()

    def gutter_clicked(self, y, x):
        cursor = self.cursorForPosition(QPoint(0, max(0, y)))
        line = cursor.blockNumber()
        if x >= self.line_number_area.width() - 22 and line in self.folding_manager.foldable:
            self.folding_manager.toggle_fold(line)
        else:
            cursor.select(QTextCursor.SelectionType.LineUnderCursor)
            cursor.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
            self.setFocus()

    # ===================================================== setPlainText / io
    def setPlainText(self, text):
        super().setPlainText(text)
        self.folding_manager.clear_folds()
        self.folding_manager.rebuild_foldable_blocks()
        self.document().setModified(False)

    # ============================================== seleções extras (destaques)
    def _rebuild_extra(self):
        sels = []
        for key in ("line", "search", "bracket", "errors"):
            sels += self._extra[key]
        self.setExtraSelections(sels)

    def set_extra(self, key, selections):
        self._extra[key] = selections
        self._rebuild_extra()

    def _update_current_line(self):
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(self.colors.current_line)
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self._extra["line"] = [sel]

    def set_search_matches(self, spans, current=-1):
        sels = []
        for i, (a, b) in enumerate(spans):
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(self.colors.search_current if i == current else self.colors.search)
            c = QTextCursor(self.document())
            c.setPosition(a)
            c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
            s.cursor = c
            sels.append(s)
        self.set_extra("search", sels)

    # ======================================================== contexto/lexer
    def _block_start_state(self, block):
        prev = block.previous()
        if not prev.isValid():
            return 0
        st = prev.userState()
        return st if st > 0 else 0

    def _context_at(self, block, col):
        """'code' | 'string' | 'comment' na posição (bloco, coluna)."""
        if not self.is_python:
            return "code"
        _, _, ctx = lex_line(block.text()[:col], self._block_start_state(block))
        return ctx or "code"

    def _brackets_before(self, block, col, max_lines=300):
        """Pilha de brackets abertos antes do cursor: (char, linha, coluna, texto_da_linha)."""
        first = block
        for _ in range(max_lines):
            if not first.previous().isValid():
                break
            first = first.previous()
        state = self._block_start_state(first) if self.is_python else 0
        stack = []
        b = first
        while b.isValid():
            text = b.text()
            if b == block:
                text = text[:col]
            if self.is_python:
                toks, state, _ = lex_line(text, state)
                for s, e, k in toks:
                    if k in ("op", "fop") and text[s] in "([{":
                        stack.append((text[s], b.blockNumber(), s, b.text()))
                    elif k in ("op", "fop") and text[s] in ")]}" and stack:
                        if OPEN.get(stack[-1][0]) == text[s]:
                            stack.pop()
            else:
                clean = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', lambda m: " " * len(m.group()), text)
                clean = clean.split("//")[0]
                for i, ch in enumerate(clean):
                    if ch in OPEN:
                        stack.append((ch, b.blockNumber(), i, b.text()))
                    elif ch in CLOSE and stack and OPEN.get(stack[-1][0]) == ch:
                        stack.pop()
            if b == block:
                break
            b = b.next()
        return stack

    def _code_before(self, block, col):
        text = block.text()[:col]
        if self.is_python:
            toks, _, ctx = lex_line(text, self._block_start_state(block))
            for s, e, k in toks:
                if k == "comment":
                    return text[:s]
        else:
            idx = text.find("//")
            if idx >= 0:
                return text[:idx]
        return text

    # ============================================================== teclado
    def keyPressEvent(self, e):
        key, mods, text = e.key(), e.modifiers(), e.text()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        K = Qt.Key

        if self.suggestion_popup.isVisible():
            if key in (K.Key_Up, K.Key_Down, K.Key_PageUp, K.Key_PageDown) and not ctrl:
                step = {K.Key_Up: -1, K.Key_Down: 1, K.Key_PageUp: -8, K.Key_PageDown: 8}[key]
                self.suggestion_popup.move_selection(step)
                return
            if key in (K.Key_Return, K.Key_Enter, K.Key_Tab) and not (ctrl or shift):
                comp = self.suggestion_popup.current_completion()
                if comp:
                    self._accept_completion(comp)
                    return
            if key == K.Key_Escape:
                self._hide_popups()
                return
        elif key == K.Key_Escape and self.signature_tip.isVisible():
            self.signature_tip.hide()
            return

        if ctrl and key == K.Key_Space:
            self._request_completion(manual=True)
            return
        if ctrl and not shift and key == K.Key_Slash:
            self.toggle_comment()
            return
        if ctrl and key == K.Key_BracketRight:
            self._shift_selected_lines(True)
            return
        if ctrl and key == K.Key_BracketLeft:
            self._shift_selected_lines(False)
            return
        if ctrl and shift and key == K.Key_K:
            self.delete_line()
            return
        if ctrl and key in (K.Key_Return, K.Key_Enter):
            self.insert_line(above=shift)
            return
        if ctrl and key in (K.Key_Equal, K.Key_Plus):
            self.zoom(1)
            return
        if ctrl and key == K.Key_Minus:
            self.zoom(-1)
            return
        if ctrl and key == K.Key_0:
            self.reset_zoom()
            return
        if alt and shift and key in (K.Key_Down, K.Key_Up):
            self.duplicate_lines(key == K.Key_Down)
            return
        if alt and not shift and key in (K.Key_Down, K.Key_Up):
            self.move_lines(key == K.Key_Down)
            return
        if ctrl and shift and key == K.Key_BracketLeft:
            self.folding_manager.fold_all()
            return
        if ctrl and shift and key == K.Key_BracketRight:
            self.folding_manager.unfold_all()
            return

        if key in (K.Key_Return, K.Key_Enter) and not ctrl:
            self._handle_enter()
            return
        if key == K.Key_Tab and not ctrl:
            self._handle_tab()
            return
        if key == K.Key_Backtab:
            self._shift_selected_lines(False)
            return
        if key == K.Key_Backspace and not ctrl and not alt:
            if self._handle_backspace():
                self._after_edit_key(key, "")
                return
        if key == K.Key_Home and not ctrl:
            self._smart_home(shift)
            return

        if text and text.isprintable() and not ctrl and not alt:
            if self._try_autopair(text):
                self._after_edit_key(key, text)
                return
            super().keyPressEvent(e)
            if text == ":" and self.is_python:
                self._auto_dedent()
            self._after_edit_key(key, text)
            return

        super().keyPressEvent(e)
        self._after_edit_key(key, text)

    def focusOutEvent(self, e):
        # o foco pode ir para a própria janela flutuante do popup: nesse caso não fecha
        from PySide6.QtWidgets import QApplication
        active = QApplication.activeWindow()
        if active not in (self.suggestion_popup, self.signature_tip):
            self._hide_popups()
        super().focusOutEvent(e)

    def _hide_popups(self):
        self.suggestion_popup.hide()
        self.signature_tip.hide()

    # -------------------------------------------------------------- Enter
    def _handle_enter(self):
        cur = self.textCursor()
        cur.beginEditBlock()
        if cur.hasSelection():
            cur.removeSelectedText()
        block = cur.block()
        text = block.text()
        col = cur.positionInBlock()
        ws = _leading_ws(text)
        ws = ws[:col] if col < len(ws) else ws
        before, after = text[:col], text[col:]
        ctx = self._context_at(block, col)
        if ctx == "string":
            cur.insertText("\n" + ws)
            cur.endEditBlock()
            self.setTextCursor(cur)
            self._hide_popups()
            return
        code = self._code_before(block, col).rstrip()
        stack = self._brackets_before(block, col)
        new = ws
        if code and code[-1] in OPEN and after.lstrip()[:1] == OPEN[code[-1]]:
            cur.insertText("\n" + ws + INDENT)
            pos = cur.position()
            cur.insertText("\n" + ws)
            cur.setPosition(pos)
            cur.endEditBlock()
            self.setTextCursor(cur)
            self._hide_popups()
            return
        if stack:
            ch, ln, c0, ltext = stack[-1]
            if ltext[c0 + 1:].strip() == "" or ln == block.blockNumber() and not before[c0 + 1:].strip():
                new = _leading_ws(ltext) + INDENT
            else:
                new = " " * (c0 + 1)
        elif self.is_python:
            if code.endswith(":"):
                new = ws + INDENT
            elif re.match(r"(return|pass|break|continue|raise)\b", code.lstrip()) \
                    and ws.endswith(INDENT):
                new = ws[:-len(INDENT)]
        else:
            if code.endswith(("{", "(", "[")):
                new = ws + INDENT
        cur.insertText("\n" + new)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        self._hide_popups()

    # ---------------------------------------------------------------- Tab
    def _handle_tab(self):
        cur = self.textCursor()
        if cur.hasSelection() and cur.document().findBlock(cur.selectionStart()) != \
                cur.document().findBlock(cur.selectionEnd()):
            self._shift_selected_lines(True)
            return
        if cur.hasSelection():
            cur.removeSelectedText()
        col = cur.positionInBlock()
        cur.insertText(" " * (4 - col % 4))
        self.setTextCursor(cur)
        self._hide_popups()

    def _selected_block_range(self):
        cur = self.textCursor()
        doc = self.document()
        a, b = cur.selectionStart(), cur.selectionEnd()
        first = doc.findBlock(a)
        last = doc.findBlock(b)
        if cur.hasSelection() and b == last.position() and last != first:
            last = last.previous()
        return first.blockNumber(), last.blockNumber()

    def _transform_lines(self, first, last, func):
        """Aplica func(texto)->texto às linhas e mantém a seleção."""
        cur = self.textCursor()
        doc = self.document()
        sel = cur.hasSelection()
        anchor_b, anchor_c = doc.findBlock(cur.anchor()).blockNumber(), cur.anchor() - doc.findBlock(cur.anchor()).position()
        pos_b, pos_c = cur.blockNumber(), cur.positionInBlock()
        deltas = {}
        cur.beginEditBlock()
        for n in range(first, last + 1):
            b = doc.findBlockByNumber(n)
            old = b.text()
            new = func(old)
            if new != old:
                c = QTextCursor(b)
                c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                c.insertText(new)
            deltas[n] = len(new) - len(old)
        cur.endEditBlock()
        def fix(bn, col):
            d = deltas.get(bn, 0)
            return max(0, col + d) if col > 0 else 0
        new_cur = QTextCursor(doc)
        ab = doc.findBlockByNumber(anchor_b)
        pb = doc.findBlockByNumber(pos_b)
        new_cur.setPosition(ab.position() + min(fix(anchor_b, anchor_c), len(ab.text())))
        new_cur.setPosition(pb.position() + min(fix(pos_b, pos_c), len(pb.text())),
                            QTextCursor.MoveMode.KeepAnchor if sel else QTextCursor.MoveMode.MoveAnchor)
        self.setTextCursor(new_cur)

    def _shift_selected_lines(self, indent):
        first, last = self._selected_block_range()
        if indent:
            self._transform_lines(first, last, lambda t: INDENT + t if t.strip() else t)
        else:
            def un(t):
                if t.startswith("\t"):
                    return t[1:]
                n = min(4, len(t) - len(t.lstrip(" ")))
                return t[n:]
            self._transform_lines(first, last, un)

    # ---------------------------------------------------------- Backspace
    def _handle_backspace(self):
        cur = self.textCursor()
        if cur.hasSelection():
            return False
        block = cur.block()
        text = block.text()
        col = cur.positionInBlock()
        if col == 0:
            return False
        before = text[:col]
        if before.strip() == "" and "\t" not in before:
            n = col % 4 or 4
            n = min(n, col)
            cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, n)
            cur.removeSelectedText()
            self.setTextCursor(cur)
            return True
        nxt = text[col] if col < len(text) else ""
        prv = text[col - 1]
        if (prv in OPEN and nxt == OPEN[prv]) or (prv in QUOTES and nxt == prv):
            cur.beginEditBlock()
            cur.deletePreviousChar()
            cur.deleteChar()
            cur.endEditBlock()
            self.setTextCursor(cur)
            return True
        return False

    def _smart_home(self, shift):
        cur = self.textCursor()
        block = cur.block()
        text = block.text()
        first = len(text) - len(text.lstrip())
        col = cur.positionInBlock()
        target = 0 if (col == first and first != 0) or first == len(text) and col != 0 else first
        if first == len(text):
            target = 0
        cur.setPosition(block.position() + target,
                        QTextCursor.MoveMode.KeepAnchor if shift else QTextCursor.MoveMode.MoveAnchor)
        self.setTextCursor(cur)

    # --------------------------------------------------------- auto-pares
    def _try_autopair(self, ch):
        cur = self.textCursor()
        if cur.hasSelection() and (ch in OPEN or ch in QUOTES):
            sel = cur.selectedText()
            closer = OPEN.get(ch, ch)
            start = cur.selectionStart()
            cur.beginEditBlock()
            cur.insertText(ch + sel + closer)
            cur.setPosition(start + 1)
            cur.setPosition(start + 1 + len(sel), QTextCursor.MoveMode.KeepAnchor)
            cur.endEditBlock()
            self.setTextCursor(cur)
            return True
        block = cur.block()
        text = block.text()
        col = cur.positionInBlock()
        nxt = text[col] if col < len(text) else ""
        prv = text[col - 1] if col > 0 else ""
        before = text[:col]
        if ch in CLOSE and nxt == ch:
            cur.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(cur)
            return True
        can_pair_before = nxt == "" or nxt in " \t)]};:.,"
        if ch in OPEN:
            if self._context_at(block, col) != "code" or not can_pair_before:
                return False
            cur.insertText(ch + OPEN[ch])
            cur.movePosition(QTextCursor.MoveOperation.Left)
            self.setTextCursor(cur)
            return True
        if ch in QUOTES:
            if nxt == ch:
                cur.movePosition(QTextCursor.MoveOperation.Right)
                self.setTextCursor(cur)
                return True
            ctx = self._context_at(block, col)
            if ctx != "code":
                return False
            if self.is_python and before.endswith(ch * 2) and not before.endswith(ch * 3):
                cur.insertText(ch * 4)
                cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, 3)
                self.setTextCursor(cur)
                return True
            if (prv.isalnum() or prv == "_") and not (
                    self.is_python and re.search(r"(?<![\w])[rRbBuUfF]{1,2}$", before)):
                return False
            if not can_pair_before:
                return False
            cur.insertText(ch + ch)
            cur.movePosition(QTextCursor.MoveOperation.Left)
            self.setTextCursor(cur)
            return True
        return False

    # --------------------------------------------------------- auto-dedent
    def _auto_dedent(self):
        cur = self.textCursor()
        block = cur.block()
        text = block.text()
        m = re.match(r"^\s*(else|elif|except|finally)\b.*:\s*$", text)
        if not m or cur.positionInBlock() != len(text.rstrip()):
            return
        kw = m.group(1)
        allowed = DEDENT_RULES[kw]
        ws = _leading_ws(text)
        ci = len(ws.expandtabs(4))
        b = block.previous()
        target = None
        while b.isValid():
            t = b.text()
            if t.strip() and not t.strip().startswith("#"):
                bi = len(_leading_ws(t).expandtabs(4))
                first = t.strip().split(None, 1)[0].rstrip(":(")
                if bi == ci and first in allowed:
                    return
                if bi < ci:
                    if first in allowed:
                        target = _leading_ws(t)
                    break
            b = b.previous()
        if target is None or target == ws:
            return
        c = QTextCursor(block)
        c.setPosition(block.position())
        c.setPosition(block.position() + len(ws), QTextCursor.MoveMode.KeepAnchor)
        c.insertText(target)
        self.setTextCursor(QTextCursor(self.textCursor()))

    # ------------------------------------------------------- comentar linha
    def toggle_comment(self):
        first, last = self._selected_block_range()
        doc = self.document()
        lines = [doc.findBlockByNumber(n).text() for n in range(first, last + 1)]
        mark = self.comment_prefix.strip()
        nonempty = [l for l in lines if l.strip()]
        if not nonempty:
            return
        all_commented = all(l.lstrip().startswith(mark) for l in nonempty)
        indent = min(len(l) - len(l.lstrip()) for l in nonempty)

        def tf(t):
            if not t.strip():
                return t
            if all_commented:
                i = len(t) - len(t.lstrip())
                rest = t[i:][len(mark):]
                if rest.startswith(" "):
                    rest = rest[1:]
                return t[:i] + rest
            return t[:indent] + self.comment_prefix + t[indent:]
        self._transform_lines(first, last, tf)

    # ------------------------------------------------ operações com linhas
    def delete_line(self):
        first, last = self._selected_block_range()
        doc = self.document()
        a = doc.findBlockByNumber(first)
        b = doc.findBlockByNumber(last)
        cur = self.textCursor()
        cur.setPosition(a.position())
        end = b.position() + b.length()
        if b.next().isValid():
            cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        else:
            cur.setPosition(b.position() + b.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            if a.previous().isValid():
                cur.setPosition(a.previous().position() + a.previous().length() - 1)
                cur.setPosition(b.position() + b.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        cur.removeSelectedText()
        self.setTextCursor(cur)

    def insert_line(self, above=False):
        cur = self.textCursor()
        block = cur.block()
        ws = _leading_ws(block.text())
        cur.beginEditBlock()
        if above:
            cur.setPosition(block.position())
            cur.insertText(ws + "\n")
            cur.movePosition(QTextCursor.MoveOperation.Left)
        else:
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            code = self._code_before(block, len(block.text())).rstrip()
            extra = INDENT if (self.is_python and code.endswith(":")) or code.endswith("{") else ""
            cur.insertText("\n" + ws + extra)
        cur.endEditBlock()
        self.setTextCursor(cur)

    def duplicate_lines(self, down):
        first, last = self._selected_block_range()
        doc = self.document()
        lines = [doc.findBlockByNumber(n).text() for n in range(first, last + 1)]
        cur = self.textCursor()
        cur.beginEditBlock()
        b = doc.findBlockByNumber(last)
        cur.setPosition(b.position() + len(b.text()))
        cur.insertText("\n" + "\n".join(lines))
        cur.endEditBlock()
        target = last + 1 if down else first
        nb = doc.findBlockByNumber(target)
        c = self.textCursor()
        c.setPosition(nb.position() + min(self.textCursor().positionInBlock(), len(nb.text())))
        self.setTextCursor(c)

    def move_lines(self, down):
        first, last = self._selected_block_range()
        doc = self.document()
        if (down and last + 1 >= doc.blockCount()) or (not down and first == 0):
            return
        sel = self.textCursor().hasSelection()
        lines = [doc.findBlockByNumber(n).text() for n in range(first, last + 1)]
        if down:
            other = doc.findBlockByNumber(last + 1).text()
            start, end, new = first, last + 1, [other] + lines
        else:
            other = doc.findBlockByNumber(first - 1).text()
            start, end, new = first - 1, last, lines + [other]
        a = doc.findBlockByNumber(start)
        b = doc.findBlockByNumber(end)
        cur = self.textCursor()
        cur.beginEditBlock()
        cur.setPosition(a.position())
        cur.setPosition(b.position() + len(b.text()), QTextCursor.MoveMode.KeepAnchor)
        cur.insertText("\n".join(new))
        cur.endEditBlock()
        shift = 1 if down else -1
        s = doc.findBlockByNumber(first + shift)
        e = doc.findBlockByNumber(last + shift)
        c = QTextCursor(doc)
        if sel:
            c.setPosition(s.position())
            c.setPosition(e.position() + len(e.text()), QTextCursor.MoveMode.KeepAnchor)
        else:
            c.setPosition(s.position() + min(len(s.text()), self.textCursor().positionInBlock()))
        self.setTextCursor(c)

    def goto_line(self, line, col=0):
        block = self.document().findBlockByNumber(max(0, line - 1))
        if not block.isValid():
            block = self.document().lastBlock()
        self.folding_manager.reveal(block.blockNumber())
        c = self.textCursor()
        c.setPosition(block.position() + min(col, len(block.text())))
        self.setTextCursor(c)
        self.centerCursor()
        self.setFocus()

    # ============================================================ autocomplete
    def _after_edit_key(self, key, text):
        if not (self.suggestion_enabled):
            return
        K = Qt.Key
        pop = self.suggestion_popup.isVisible()
        if text and (WORD.match(text) or text == "."):
            self._comp_hints = False
            if text == "." or not pop:
                self._comp_timer.start()
            else:
                self._refresh_popup()
        elif key in (K.Key_Backspace, K.Key_Delete):
            if pop:
                self._refresh_popup()
        elif text:
            self.suggestion_popup.hide()
        if text in ("(", ",", ")") or (key == K.Key_Backspace and self.signature_tip.isVisible()):
            self._sig_timer.start()
        if text in ("(", ",") and self.is_python:
            self._comp_hints = True          # só sugere valores de parâmetros (Enum/Literal)
            self._comp_timer.start()

    def _on_cursor_moved(self):
        self._update_current_line()
        self._update_bracket_match()
        self._rebuild_extra()
        self.line_number_area.update()
        cur = self.textCursor()
        self.cursor_info_changed.emit(cur.blockNumber() + 1, cur.positionInBlock() + 1)
        if cur.block().isValid() and not cur.block().isVisible():
            self.folding_manager.reveal(cur.blockNumber())
        if self.suggestion_popup.isVisible() and not self._cursor_in_word():
            self.suggestion_popup.hide()
        if self.signature_tip.isVisible():
            self._sig_timer.start()
        self._notify_diag_for_line()

    def _cursor_in_word(self):
        cur = self.textCursor()
        pos = cur.position()
        if pos < self._comp_anchor:
            return False
        text = self.document().toPlainText()[self._comp_anchor:pos] if pos - self._comp_anchor < 200 else "!"
        return all(WORD.match(c) for c in text)

    def _word_items(self):
        words = set(re.findall(r"[A-Za-z_]\w{2,}", self.toPlainText()))
        return [Completion(w, "text", 2) for w in words]

    def _ensure_service(self):
        if self._service is None:
            self._service = intel_service()
            self._service.completionsReady.connect(self._on_completions)
            self._service.signatureReady.connect(self._on_signature)
        return self._service

    def _request_completion(self, manual=False):
        if not self.suggestion_enabled:
            return
        cur = self.textCursor()
        block = cur.block()
        col = cur.positionInBlock()
        text = block.text()
        start = col
        while start > 0 and WORD.match(text[start - 1]):
            start -= 1
        prefix = text[start:col]
        after_dot = start > 0 and text[start - 1] == "."
        hints = self._comp_hints
        self._comp_hints = False
        self._comp_only_hints = hints
        if not manual:
            if self._context_at(block, col) != "code":
                self.suggestion_popup.hide()
                return
            if prefix[:1].isdigit() or (not prefix and not after_dot and not hints):
                self.suggestion_popup.hide()
                return
            if after_dot and start >= 2 and text[start - 2].isdigit() and not prefix:
                return
        self._comp_anchor = block.position() + start
        self._comp_req += 1
        if self.is_python:
            self._ensure_service().request("complete", self, self._comp_req, self.toPlainText(),
                                           block.blockNumber(), col, self.file_path)
        else:
            self._on_completions(self, self._comp_req, self._word_items())

    def _has_focus(self):
        """O editor ainda é o destino das sugestões? (nenhum outro diálogo/app ativo)"""
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QGuiApplication
        if not self.isVisible() or \
                QGuiApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
            return False
        aw = QApplication.activeWindow()
        return aw is None or aw in (self.window(), self.suggestion_popup, self.signature_tip)

    def _on_completions(self, owner, req, items):
        if owner is not self or req != self._comp_req or not self._has_focus():
            return
        self._comp_items = items or []
        self._refresh_popup()

    @staticmethod
    def _score(name, prefix):
        n, p = name.lower(), prefix.lower()
        if not p:
            return 1
        if name.startswith(prefix):
            return 0
        if n.startswith(p):
            return 1
        parts = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name)
        if p and "".join(x[0] for x in parts).lower().startswith(p):
            return 2
        if p in n:
            return 3
        it = iter(n)
        if len(p) >= 2 and all(c in it for c in p):
            return 4
        return None

    def _refresh_popup(self):
        cur = self.textCursor()
        pos = cur.position()
        if pos < self._comp_anchor:
            self.suggestion_popup.hide()
            return
        prefix = self.document().toPlainText()[self._comp_anchor:pos]
        if not all(WORD.match(c) for c in prefix):
            self.suggestion_popup.hide()
            return
        ranked = []
        for it in self._comp_items:
            if self._comp_only_hints and it.priority > -2:
                continue
            if it.name.startswith("_") and not prefix.startswith("_"):
                continue
            s = self._score(it.name, prefix)
            if s is not None:
                ranked.append((s, it.priority, it.name.lower(), it))
        ranked.sort(key=lambda t: t[:3])
        items = [t[3] for t in ranked[:200]]
        if not items or (len(items) == 1 and items[0].name == prefix):
            self.suggestion_popup.hide()
            return
        anchor_cur = QTextCursor(self.document())
        anchor_cur.setPosition(self._comp_anchor)
        rect = self.cursorRect(anchor_cur)
        top_left = self.viewport().mapToGlobal(rect.topLeft())
        if self.suggestion_popup.isVisible():
            self.suggestion_popup.set_items(items)
        else:
            self.suggestion_popup.show_items(items, top_left, rect.height())

    def _accept_completion(self, comp):
        cur = self.textCursor()
        cur.beginEditBlock()
        cur.setPosition(self._comp_anchor)
        cur.setPosition(self.textCursor().position(), QTextCursor.MoveMode.KeepAnchor)
        block = cur.block()
        if comp.insert:
            ws = _leading_ws(block.text())
            body = comp.insert.replace("\n", "\n" + ws)
            body = re.sub(r"\$\{(\w+)\}", r"\1", body)
            marker = body.find("$0")
            body = body.replace("$0", "")
            start = cur.selectionStart()
            cur.insertText(body)
            if marker >= 0:
                cur.setPosition(start + marker)
        else:
            cur.insertText(comp.name)
        if comp.auto_import:
            self._insert_import(*comp.auto_import)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.suggestion_popup.hide()
        self.setFocus()

    def _insert_import(self, module, name):
        """Adiciona `from módulo import nome` no topo do arquivo (junto de um import existente)."""
        doc = self.document()
        tree, _ = parse_tolerant(self.toPlainText())
        insert_after = -1      # número da linha (0-based) depois da qual inserir
        merged = False
        if tree is not None:
            body = tree.body
            for i, node in enumerate(body):
                is_doc = (i == 0 and isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant)
                          and isinstance(node.value.value, str))
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    insert_after = node.end_lineno - 1
                    if isinstance(node, ast.ImportFrom) and node.module == module and not node.level \
                            and node.lineno == node.end_lineno and "*" not in [a.name for a in node.names]:
                        if name in [a.name for a in node.names]:
                            return
                        blk = doc.findBlockByNumber(node.lineno - 1)
                        txt = blk.text()
                        if "#" not in txt and "(" not in txt:
                            c = QTextCursor(blk)
                            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                            c.insertText(f", {name}")
                            merged = True
                            break
                elif is_doc:
                    insert_after = node.end_lineno - 1
                else:
                    break
        if merged:
            return
        c = QTextCursor(doc)
        if insert_after >= 0:
            blk = doc.findBlockByNumber(insert_after)
            c.setPosition(blk.position() + len(blk.text()))
            c.insertText(f"\nfrom {module} import {name}")
        else:
            c.setPosition(0)
            first = doc.firstBlock().text().strip()
            c.insertText(f"from {module} import {name}\n" + ("\n" if first and not first.startswith(("import ", "from ")) else ""))

    # --------------------------------------------------------- assinatura
    def _request_signature(self):
        if not self.is_python or not self.suggestion_enabled:
            return
        cur = self.textCursor()
        block = cur.block()
        col = cur.positionInBlock()
        if self._context_at(block, col) != "code":
            self.signature_tip.hide()
            return
        stack = self._brackets_before(block, col)
        if not stack or stack[-1][0] != "(":
            self.signature_tip.hide()
            return
        self._sig_req += 1
        self._ensure_service().request("signature", self, self._sig_req, self.toPlainText(),
                                       block.blockNumber(), col, self.file_path)

    def _on_signature(self, owner, req, info):
        if owner is not self or req != self._sig_req or not self._has_focus():
            return
        if not info:
            self.signature_tip.hide()
            return
        rect = self.cursorRect()
        self.signature_tip.show_signature(info, self.viewport().mapToGlobal(rect.topLeft()),
                                          rect.height())

    # ======================================================= par de colchetes
    def _update_bracket_match(self):
        sels = []
        cur = self.textCursor()
        doc = self.document()
        pos = cur.position()
        for p in (pos, pos - 1):
            if p < 0 or p >= doc.characterCount():
                continue
            ch = doc.characterAt(p)
            if ch in OPEN or ch in CLOSE:
                m = self._find_match(p, ch)
                if m is not None:
                    for q in (p, m):
                        s = QTextEdit.ExtraSelection()
                        s.format.setBackground(self.colors.bracket)
                        c = QTextCursor(doc)
                        c.setPosition(q)
                        c.setPosition(q + 1, QTextCursor.MoveMode.KeepAnchor)
                        s.cursor = c
                        sels.append(s)
                break
        self._extra["bracket"] = sels

    def _code_spans(self, block, cache):
        n = block.blockNumber()
        if n not in cache:
            spans = []
            if self.is_python:
                toks, _, _ = lex_line(block.text(), self._block_start_state(block))
                spans = [(s, e) for s, e, k in toks if k in ("string", "comment")]
            cache[n] = spans
        return cache[n]

    def _is_code(self, block, col, cache):
        return not any(s <= col < e for s, e in self._code_spans(block, cache))

    def _find_match(self, p, ch, limit=20000):
        doc = self.document()
        forward = ch in OPEN
        target = OPEN.get(ch) or CLOSE[ch]
        cache = {}
        b0 = doc.findBlock(p)
        if not self._is_code(b0, p - b0.position(), cache):
            return None
        depth, i, steps = 0, p, 0
        end = doc.characterCount()
        while 0 <= i < end and steps < limit:
            c = doc.characterAt(i)
            if c == ch or c == target:
                b = doc.findBlock(i)
                if self._is_code(b, i - b.position(), cache):
                    depth += 1 if c == ch else -1
                    if depth == 0:
                        return i
            i += 1 if forward else -1
            steps += 1
        return None

    # ============================================================ diagnósticos
    def _run_diagnostics(self):
        sels, diag = [], []
        if self.is_python:
            src = self.toPlainText()
            try:
                ast.parse(src)
            except SyntaxError as e:
                try:
                    ln = max(1, e.lineno or 1)
                    block = self.document().findBlockByNumber(ln - 1)
                    text = block.text()
                    c0 = max(0, (e.offset or 1) - 1)
                    c1 = c0 + 1
                    if e.end_lineno == e.lineno and e.end_offset and e.end_offset - 1 > c0:
                        c1 = e.end_offset - 1
                    else:
                        m = re.match(r"\w+|\S", text[c0:])
                        c1 = c0 + (len(m.group()) if m else 1)
                    if c0 >= len(text):
                        c0 = max(0, len(text.rstrip()) - 1)
                        c1 = max(c0 + 1, len(text))
                    s = QTextEdit.ExtraSelection()
                    s.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
                    s.format.setUnderlineColor(self.colors.error)
                    c = QTextCursor(self.document())
                    c.setPosition(block.position() + c0)
                    c.setPosition(block.position() + min(c1, len(text)) if len(text) else block.position(),
                                  QTextCursor.MoveMode.KeepAnchor)
                    s.cursor = c
                    sels.append(s)
                    diag.append((ln, e.msg))
                except Exception:
                    pass
            except (ValueError, RecursionError):
                pass
        self._diagnostics = diag
        self.set_extra("errors", sels)
        self._notify_diag_for_line()

    def _notify_diag_for_line(self):
        if self._diagnostics:
            ln, msg = self._diagnostics[0]
            self.diagnostics_changed.emit(f"⚠ Linha {ln}: {msg}")
        else:
            self.diagnostics_changed.emit("")

    # ======================================================= desenho extra
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        fm = self.fontMetrics()
        cw = fm.horizontalAdvance(" ")
        off = self.contentOffset()
        x0 = off.x() + self.document().documentMargin()
        # --- guias de indentação
        rows = []
        block = self.firstVisibleBlock()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(off)
            if geo.top() > self.viewport().height():
                break
            if block.isVisible():
                t = block.text()
                ind = len(t) - len(t.lstrip()) if t.strip() else None
                if ind is not None:
                    ind = len(t[:ind].expandtabs(4))
                rows.append([geo.top(), geo.height(), ind])
            block = block.next()
        last = None
        for r in rows:
            if r[2] is None:
                continue
            last = r[2]
        prev = 0
        for i, r in enumerate(rows):
            if r[2] is None:
                nxt = next((q[2] for q in rows[i + 1:] if q[2] is not None), 0)
                r[2] = min(prev, nxt)
            else:
                prev = r[2]
        p.setPen(self.colors.guide)
        for top, h, ind in rows:
            for lvl in range(0, (ind or 0) // 4):
                x = int(x0 + lvl * 4 * cw)
                p.drawLine(x, int(top), x, int(top + h))
        # --- marcador "…" nas linhas dobradas
        fold = self.folding_manager
        if fold._any_folded:
            block = self.firstVisibleBlock()
            while block.isValid():
                geo = self.blockBoundingGeometry(block).translated(off)
                if geo.top() > self.viewport().height():
                    break
                n = block.blockNumber()
                if block.isVisible() and n in fold.foldable and fold.is_folded(n):
                    x = int(x0 + fm.horizontalAdvance(block.text()) + 8)
                    r = QRect(x, int(geo.top()) + 2, 26, int(geo.height()) - 4)
                    p.setPen(self.colors.gutter_fg)
                    p.setBrush(self.colors.current_line)
                    p.drawRoundedRect(r, 3, 3)
                    p.drawText(r, Qt.AlignmentFlag.AlignCenter, "…")
                block = block.next()
        p.end()

    # =============================================== compat. com versão antiga
    def show_suggestions(self):
        self._request_completion(manual=True)

    def insert_suggestion(self, text):
        self._accept_completion(Completion(text, "text"))

    def update_fold_area(self):
        self.line_number_area.update()
