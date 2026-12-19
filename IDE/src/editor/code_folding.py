# editor/code_folding.py - dobra de código (code folding) corrigida
import re

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextBlockUserData

from .python_lexer import lex_line


class _FoldData(QTextBlockUserData):
    """Estado de dobra preso ao próprio bloco (sobrevive a inserções/remoções de linhas)."""
    def __init__(self, folded=False):
        super().__init__()
        self.folded = folded


_STR_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')


class CodeFoldingManager(QObject):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.foldable = {}          # linha inicial -> linha final
        self.current_language = "python"
        self._any_folded = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self.rebuild_foldable_blocks)
        editor.document().contentsChanged.connect(lambda: self._timer.start())

    # compatibilidade com a versão anterior
    @property
    def foldable_blocks(self):
        return sorted(self.foldable.items())

    @property
    def folded_blocks(self):
        return {s for s in self.foldable if self.is_folded(s)}

    def detect_language(self):
        ext = getattr(self.editor, "current_language", None) or ".py"
        self.current_language = "python" if ext in (".py", ".pyw") else "c_style"
        self.rebuild_foldable_blocks()

    # ------------------------------------------------------------- análise
    def rebuild_foldable_blocks(self):
        try:
            doc = self.editor.document()
            if self.current_language == "python":
                self.foldable = self._python_blocks(doc)
            else:
                self.foldable = self._cstyle_blocks(doc)
            self._apply()
        except Exception as e:  # nunca derrubar o editor por causa de folding
            print(f"Erro ao reconstruir blocos: {e}")
        self.editor.line_number_area.update()

    @staticmethod
    def _code_part(text, state):
        if state == 0 and "#" not in text:
            return text
        toks, _, _ = lex_line(text, state)
        for s, e, k in toks:
            if k == "comment":
                return text[:s]
        return text

    def _python_blocks(self, doc):
        lines, states = [], []
        b = doc.begin()
        prev = 0
        while b.isValid():
            lines.append(b.text())
            states.append(prev)
            st = b.userState()
            prev = st if st > 0 else 0
            b = b.next()
        n = len(lines)
        indents = [len(t) - len(t.lstrip()) if t.strip() else None for t in lines]
        res = {}
        for i, text in enumerate(lines):
            if states[i] != 0 or not text.strip():
                continue
            code = self._code_part(text, 0).rstrip()
            if not code.endswith(":") or code.lstrip().startswith("#"):
                continue
            j, last = i + 1, None
            while j < n:
                if indents[j] is not None:
                    if indents[j] <= indents[i]:
                        break
                    last = j
                j += 1
            if last is not None and last > i:
                res[i] = last
        # strings de várias linhas (docstrings)
        start = None
        for i in range(n):
            before = states[i]
            after = states[i + 1] if i + 1 < n else 0
            if before == 0 and after != 0:
                start = i
            elif before != 0 and after == 0 and start is not None:
                if i > start:
                    res.setdefault(start, i)
                start = None
        return res

    def _cstyle_blocks(self, doc):
        res, stack = {}, []
        b, n = doc.begin(), 0
        in_block_comment = False
        while b.isValid():
            t = b.text()
            if in_block_comment:
                if "*/" in t:
                    in_block_comment = False
                    t = t.split("*/", 1)[1]
                else:
                    b, n = b.next(), n + 1
                    continue
            t = _STR_RE.sub('""', t)
            t = re.sub(r"/\*.*?\*/", "", t)
            if "/*" in t:
                in_block_comment = True
                t = t.split("/*", 1)[0]
            t = t.split("//", 1)[0]
            for ch in t:
                if ch == "{":
                    stack.append(n)
                elif ch == "}" and stack:
                    s = stack.pop()
                    if n > s:
                        res[s] = n
            b, n = b.next(), n + 1
        return res

    # -------------------------------------------------------------- estado
    def is_folded(self, line):
        d = self.editor.document().findBlockByNumber(line).userData()
        return isinstance(d, _FoldData) and d.folded

    def _apply(self):
        doc = self.editor.document()
        if not self._any_folded:
            return
        hidden, still = set(), False
        for s, e in self.foldable.items():
            if self.is_folded(s):
                hidden.update(range(s + 1, e + 1))
                still = True
        # dobras que deixaram de ser válidas
        b = doc.begin()
        while b.isValid():
            d = b.userData()
            if isinstance(d, _FoldData) and d.folded and b.blockNumber() not in self.foldable:
                d.folded = False
            b = b.next()
        changed_from, changed_to = None, None
        b = doc.begin()
        while b.isValid():
            vis = b.blockNumber() not in hidden
            if b.isVisible() != vis:
                b.setVisible(vis)
                if changed_from is None:
                    changed_from = b.position()
                changed_to = b.position() + b.length()
            b = b.next()
        self._any_folded = still
        if changed_from is not None:
            doc.markContentsDirty(changed_from, changed_to - changed_from)
            self.editor.viewport().update()

    def toggle_fold(self, line):
        if line not in self.foldable:
            return False
        block = self.editor.document().findBlockByNumber(line)
        d = block.userData()
        if not isinstance(d, _FoldData):
            d = _FoldData(False)
            block.setUserData(d)
            self._refs = getattr(self, "_refs", [])
            self._refs.append(d)
        d.folded = not d.folded
        self._any_folded = True
        # se o cursor ficou dentro da área dobrada, move para a linha inicial
        if d.folded:
            cur = self.editor.textCursor()
            if line < cur.blockNumber() <= self.foldable[line]:
                cur.setPosition(block.position() + block.length() - 1)
                self.editor.setTextCursor(cur)
        self._apply()
        self.editor.line_number_area.update()
        return True

    def reveal(self, block_number):
        """Desdobra tudo que esconde a linha indicada."""
        changed = False
        for s, e in self.foldable.items():
            if s < block_number <= e and self.is_folded(s):
                self.editor.document().findBlockByNumber(s).userData().folded = False
                changed = True
        if changed:
            self._apply()

    def fold_all(self):
        for s in self.foldable:
            if not self.is_folded(s):
                self.toggle_fold(s)

    def unfold_all(self):
        for s in list(self.foldable):
            if self.is_folded(s):
                self.toggle_fold(s)

    def clear_folds(self):
        self._any_folded = False
        self.foldable = {}
        self._refs = []

    def fold_block(self, start, end=None):
        if start in self.foldable and not self.is_folded(start):
            return self.toggle_fold(start)
        return False

    def unfold_block(self, start):
        if start in self.foldable and self.is_folded(start):
            return self.toggle_fold(start)
        return False
