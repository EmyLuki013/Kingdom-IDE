"""Lexer Python linha-a-linha (com estado para strings de várias linhas)
e passe semântico que imita as cores do VSCode/Pylance."""
import ast
import builtins
import re

KW_FLOW = frozenset("if elif else for while break continue return try except finally "
                    "raise with assert yield pass import from as await".split())
KW_BLUE = frozenset("def class lambda and or not in is global nonlocal del async".split())
CONSTS = frozenset(("None", "True", "False"))

BUILTIN_CLASSES = set()
BUILTIN_FUNCS = set()
for _n in dir(builtins):
    if _n.startswith("_"):
        continue
    _o = getattr(builtins, _n)
    if isinstance(_o, type):
        BUILTIN_CLASSES.add(_n)
    elif callable(_o):
        BUILTIN_FUNCS.add(_n)

_IDENT = re.compile(r"[^\W\d]\w*")
_NUMBER = re.compile(
    r"0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|"
    r"(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d[\d_]*)?[jJ]?")
_ESCAPE = re.compile(r"\\(?:[\\'\"abfnrtv]|[0-7]{1,3}|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}"
                     r"|U[0-9a-fA-F]{8}|N\{[^}]*\})")
_DECORATOR = re.compile(r"@[\w.]+")
_STR_PREFIX = frozenset(["r", "u", "b", "f", "br", "rb", "fr", "rf"])


def _scan_string(text, i, q, is_f, is_raw, overlays):
    """Varre o corpo da string a partir de i. Retorna (fim, fechada)."""
    n = len(text)
    ql = len(q)
    while i < n:
        c = text[i]
        if c == "\\":
            if not is_raw:
                m = _ESCAPE.match(text, i)
                if m:
                    overlays.append((i, m.end(), "escape"))
                    i = m.end()
                    continue
            i += 2
            continue
        if text.startswith(q, i):
            return i + ql, True
        if is_f and c == "{":
            if text.startswith("{{", i):
                i += 2
                continue
            k, depth, spec = i + 1, 0, False
            while k < n:
                ch = text[k]
                if ch in "([{":
                    depth += 1
                elif ch in ")]":
                    depth -= 1
                elif ch == "}":
                    if depth == 0:
                        break
                    depth -= 1
                elif ch in "\"'":
                    e2 = text.find(ch, k + 1)
                    if e2 == -1:
                        k = n
                        break
                    k = e2
                elif ch in ":!" and depth == 0 and not text.startswith("!=", k):
                    spec = True
                    break
                k += 1
            if k >= n:
                i += 1
                continue
            overlays.append((i, i + 1, "fbrace"))
            _lex_code(text, i + 1, k, overlays, overlays, fexpr=True)
            if spec:
                e3 = text.find("}", k)
                k = e3 if e3 != -1 else n
            if k < n and text[k] == "}":
                overlays.append((k, k + 1, "fbrace"))
            i = k + 1
            continue
        i += 1
    return n, False


def _lex_code(text, i, n, out, overlays, fexpr=False):
    state, ctx = 0, None
    line_start = (not fexpr) and not text[:i].strip()
    prev_char = ""
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
            continue
        if c == "#" and not fexpr:
            out.append((i, n, "comment"))
            ctx = "comment"
            i = n
            break
        start = i
        word = None
        j = i
        if c.isalpha() or c == "_" or ord(c) > 127 and c.isidentifier():
            m = _IDENT.match(text, i)
            word, j = m.group(), m.end()
            if not (word.lower() in _STR_PREFIX and j < n and text[j] in "\"'"):
                if word in KW_FLOW:
                    k = "kw_flow"
                elif word in KW_BLUE:
                    k = "kw"
                elif word in CONSTS:
                    k = "const"
                else:
                    k = "ident"
                out.append((i, j, k))
                i = j
                prev_char = "w"
                line_start = False
                continue
            prefix = word
        elif c in "\"'":
            prefix = ""
        else:
            prefix = None
        if prefix is not None:
            qc = text[j]
            triple = text.startswith(qc * 3, j)
            q = qc * 3 if triple else qc
            low = prefix.lower()
            is_f, is_raw = "f" in low, "r" in low
            end, closed = _scan_string(text, j + len(q), q, is_f, is_raw, overlays)
            out.append((start, end, "string"))
            if not closed:
                ctx = "string"
                if triple:
                    state = 1 + (qc == "'") + 2 * is_f + 4 * is_raw
            i = end
            prev_char = "s"
            line_start = False
            continue
        if c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit()
                           and prev_char not in ("w", ")", "]", "s")):
            m = _NUMBER.match(text, i)
            if m and m.end() > i:
                out.append((i, m.end(), "number"))
                i = m.end()
                prev_char = "n"
                line_start = False
                continue
        if c == "@" and line_start:
            m = _DECORATOR.match(text, i)
            if m:
                out.append((i, m.end(), "decorator"))
                i = m.end()
                line_start = False
                continue
        kind = "fop" if fexpr else "op"
        if text.startswith("->", i):
            out.append((i, i + 2, kind))
            i += 2
        else:
            out.append((i, i + 1, kind))
            i += 1
        prev_char = c
        line_start = False
    return state, ctx


def lex_line(text, state=0):
    """Retorna (tokens, estado_final, contexto_aberto).
    contexto_aberto: None | 'string' | 'comment' (no fim do texto)."""
    out, overlays = [], []
    i = 0
    if state > 0:
        b = state - 1
        q = ("'" if b & 1 else '"') * 3
        end, closed = _scan_string(text, 0, q, bool(b & 2), bool(b & 4), overlays)
        if end > 0:
            out.append((0, end, "string"))
        if not closed:
            return out + overlays, state, "string"
        i = end
    new_state, ctx = _lex_code(text, i, len(text), out, overlays)
    return out + overlays, new_state, ctx


# ---------------------------------------------------------------- símbolos
class Symbols:
    def __init__(self):
        self.classes, self.funcs, self.modules, self.shadow = set(), set(), set(), set()

    def key(self):
        return (frozenset(self.classes), frozenset(self.funcs),
                frozenset(self.modules), frozenset(self.shadow))

    def merge(self, other):
        self.classes |= other.classes
        self.funcs |= other.funcs
        self.modules |= other.modules
        self.shadow |= other.shadow


def _is_classlike(w):
    return w[:1].isupper() and not w.isupper()


def _visit(node, sym, in_class):
    for ch in ast.iter_child_nodes(node):
        if isinstance(ch, ast.ClassDef):
            sym.classes.add(ch.name)
            _visit(ch, sym, True)
        elif isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not in_class:
                sym.funcs.add(ch.name)
            for a in ch.args.posonlyargs + ch.args.args + ch.args.kwonlyargs:
                if a.arg in BUILTIN_CLASSES or a.arg in BUILTIN_FUNCS:
                    sym.shadow.add(a.arg)
            _visit(ch, sym, False)
        elif isinstance(ch, ast.Import):
            for a in ch.names:
                sym.modules.add(a.asname or a.name.split(".")[0])
        elif isinstance(ch, ast.ImportFrom):
            for a in ch.names:
                nm = a.asname or a.name
                if _is_classlike(nm):
                    sym.classes.add(nm)
        else:
            if isinstance(ch, ast.Name) and isinstance(ch.ctx, ast.Store):
                if ch.id in BUILTIN_CLASSES or ch.id in BUILTIN_FUNCS:
                    sym.shadow.add(ch.id)
            _visit(ch, sym, in_class)


_RE_CLASS = re.compile(r"^\s*class\s+(\w+)", re.M)
_RE_DEF = re.compile(r"^def\s+(\w+)|^async\s+def\s+(\w+)", re.M)
_RE_IMPORT = re.compile(r"^\s*import\s+([\w.]+)(?:\s+as\s+(\w+))?", re.M)


def build_symbols(text, previous=None):
    sym = Symbols()
    try:
        _visit(ast.parse(text), sym, False)
        return sym
    except (SyntaxError, ValueError, RecursionError):
        pass
    if previous:
        sym.merge(previous)
    sym.classes.update(_RE_CLASS.findall(text))
    for a, b in _RE_DEF.findall(text):
        sym.funcs.add(a or b)
    for mod, alias in _RE_IMPORT.findall(text):
        sym.modules.add(alias or mod.split(".")[0])
    return sym


# ------------------------------------------------------------- passe semântico
def classify(text, toks, sym):
    """Converte tokens 'ident' em func/cls/var/mod/attr/constvar/selfcls."""
    seq = []
    for s, e, k in sorted((t for t in toks if t[2] not in ("string", "escape", "comment")),
                          key=lambda t: t[0]):
        seq.append((s, e, k, text[s:e]))
    res = [t for t in toks if t[2] in ("string", "escape", "comment")]
    # strings/comments primeiro (a ordem de aplicação importa)
    res.sort(key=lambda t: 0 if t[2] in ("string", "comment") else 1)
    if not seq:
        return res
    first = seq[0][3]
    def_line = first == "def" or (first == "async" and len(seq) > 1 and seq[1][3] == "def")
    import_mode = first if first in ("import", "from") else None
    seen_import = False
    code_end = len(text)
    for t in toks:
        if t[2] == "comment":
            code_end = t[0]
    line_code = text[:code_end].rstrip()
    out = []
    for idx, (s, e, k, w) in enumerate(seq):
        if k == "ident":
            prev = seq[idx - 1][3] if idx else ""
            nxt = seq[idx + 1][3] if idx + 1 < len(seq) else ""
            kind = _ident_kind(idx, w, prev, nxt, seq, sym, def_line, import_mode,
                               seen_import, line_code)
        elif k == "kw_flow" and w == "import" and import_mode == "from":
            seen_import = True
            kind = k
        elif k in ("kw", "kw_flow", "const", "decorator", "fbrace", "number", "fop"):
            kind = k
        else:
            continue
        if w == "import":
            seen_import = True
        out.append((s, e, kind))
    return res + out


def _ident_kind(idx, w, prev, nxt, seq, sym, def_line, import_mode, seen_import, line_code):
    if prev == "def":
        return "func"
    if prev == "class":
        return "cls"
    if idx == 0 and w in ("match", "case") and line_code.endswith(":") \
            and nxt not in ("=", ".", ",", ")", ":"):
        return "kw_flow"
    if import_mode:
        if import_mode == "import" or not seen_import:
            return "mod"
        if _is_classlike(w):
            return "cls"
        return "constvar" if w.isupper() and len(w) > 1 else "var"
    if prev == ".":
        j, root = idx - 1, None
        while j >= 0 and seq[j][3] == ".":
            if j - 1 >= 0 and seq[j - 1][2] in ("ident", "const"):
                root = seq[j - 1][3]
                j -= 2
            else:
                root = None
                break
        if nxt == "(":
            return "cls" if _is_classlike(w) else "func"
        if _is_classlike(w) and root and (root in sym.modules or root in sym.classes
                                          or _is_classlike(root)):
            return "cls"
        return "attr"
    if w in ("self", "cls"):
        return "var" if def_line else "selfcls"
    if w in sym.modules:
        return "mod"
    if w in sym.classes:
        return "cls"
    if w in sym.funcs:
        return "func"
    if w not in sym.shadow:
        if w in BUILTIN_CLASSES:
            return "cls"
        if w in BUILTIN_FUNCS:
            return "func"
    if nxt == "(":
        return "cls" if _is_classlike(w) else "func"
    if w.isupper() and len(w) > 1:
        return "constvar"
    if _is_classlike(w):
        return "cls"
    return "var"
