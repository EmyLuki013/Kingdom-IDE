"""Tipos e utilitários compartilhados pelos motores de inteligência Python."""
import importlib
import inspect
import re
import sys
from dataclasses import dataclass
from typing import Callable, List, Optional

from .python_lexer import lex_line


@dataclass
class Completion:
    name: str
    kind: str                       # class function method variable constant module keyword property param snippet text
    priority: int = 1               # menor = mais relevante
    insert: Optional[str] = None    # texto de snippet ($0 = cursor)
    doc: Optional[Callable] = None  # () -> (assinatura, docstring)
    detail: str = ""                # texto discreto ao lado do nome (tipo, assinatura...)
    auto_import: Optional[tuple] = None   # (modulo, nome) -> insere "from modulo import nome"


@dataclass
class SignatureInfo:
    label: str
    params: List[str]
    index: int
    doc: str = ""


BLOCKED_MODULES = {"antigravity", "this", "idlelib", "turtledemo", "test", "lib2to3",
                   "__main__", "sitecustomize", "usercustomize", "tkinter", "turtle"}


def is_stdlib(name):
    return name in getattr(sys, "stdlib_module_names", ()) and name not in BLOCKED_MODULES


def get_module(name):
    """Módulo já carregado ou da stdlib (nunca importa código de terceiros/do projeto)."""
    if not name:
        return None
    if name in sys.modules:
        return sys.modules[name]
    if not is_stdlib(name.split(".")[0]):
        return None
    try:
        return importlib.import_module(name)
    except Exception:
        return None


def first_doc(obj):
    try:
        return inspect.getdoc(obj) or ""
    except Exception:
        return ""


def safe_sig(obj):
    try:
        return str(inspect.signature(obj))
    except (TypeError, ValueError):
        return ""


def kind_of(obj, name=""):
    if inspect.ismodule(obj):
        return "module"
    if inspect.isclass(obj):
        return "class"
    if isinstance(obj, (property, type(int.real), type(int.__add__))) and not callable(obj):
        return "property"
    if callable(obj):
        return "function"
    return "constant" if name.isupper() and len(name) > 1 else "variable"


def doc_loader(obj, name):
    def load():
        return (name + safe_sig(obj), first_doc(obj)[:1200])
    return load


_members_cache = {}


def members_of_object(obj, instance_attr=False):
    key = (id(obj), instance_attr)
    hit = _members_cache.get(key)
    if hit is not None and hit[0] is obj:
        return dict(hit[1])
    out = {}
    for name in dir(obj):
        try:
            attr = getattr(obj, name)
        except Exception:
            try:
                attr = inspect.getattr_static(obj, name)
            except Exception:
                continue
        kind = kind_of(attr, name)
        if (instance_attr or inspect.isclass(obj)) and kind == "function":
            kind = "method"
        out[name] = Completion(name, kind, 2, doc=doc_loader(attr, name))
    if len(_members_cache) > 80:
        _members_cache.clear()
    _members_cache[key] = (obj, out)
    return dict(out)


# ------------------------------------------------------------------ expressões
_PAIRS = {")": "(", "]": "[", "}": "{"}


def extract_expr(s):
    """Extrai a expressão (nomes, pontos, chamadas, índices) que termina no fim de s."""
    i = len(s)
    while i > 0:
        ch = s[i - 1]
        if ch in _PAIRS:
            depth, j = 0, i - 1
            while j >= 0:
                if s[j] in _PAIRS:
                    depth += 1
                elif s[j] in "([{":
                    depth -= 1
                    if depth == 0:
                        break
                j -= 1
            if j < 0:
                break
            i = j
        elif ch.isalnum() or ch in "_.":
            i -= 1
        elif ch in "\"'":
            j = s.rfind(ch, 0, i - 1)
            if j < 0:
                break
            i = j
            while i > 0 and s[i - 1].isalpha():
                i -= 1
        else:
            break
    return s[i:].lstrip(".")


@dataclass
class CallCtx:
    callee: str
    index: int            # índice posicional do argumento atual
    kw: Optional[str]     # nome, se estiver digitando o valor de `nome=`
    used_kwargs: set
    arg_text: str         # texto digitado do argumento (ou do valor) atual
    in_string: bool
    paren_pos: int


def analyze_call(text, max_chars=6000):
    """Descobre em qual chamada `f(` o fim de `text` está. None se não estiver numa chamada."""
    text = text[-max_chars:]
    frames = []
    state, off, ctx = 0, 0, None
    for line in text.split("\n"):
        toks, state, ctx = lex_line(line, state)
        for s, e, k in toks:
            if k not in ("op", "fop"):
                continue
            ch, pos = line[s], off + s
            if ch in "([{":
                frames.append(dict(ch=ch, pos=pos, commas=0, arg_start=pos + 1, kws=set(),
                                   kw=None, val_start=None))
            elif ch in ")]}":
                if frames:
                    frames.pop()
            elif ch == "," and frames:
                f = frames[-1]
                f["commas"] += 1
                f["arg_start"] = pos + 1
                f["kw"] = None
            elif ch == "=" and frames and frames[-1]["ch"] == "(":
                prev = line[s - 1] if s > 0 else ""
                nxt = line[s + 1] if s + 1 < len(line) else ""
                f = frames[-1]
                if nxt != "=" and prev not in "=!<>+-*/%&|^@:" and f["kw"] is None:
                    arg = text[f["arg_start"]:pos].strip()
                    if arg.isidentifier():
                        f["kw"] = arg
                        f["kws"].add(arg)
                        f["val_start"] = pos + 1
        off += len(line) + 1
    if not frames or frames[-1]["ch"] != "(":
        return None
    f = frames[-1]
    head = text[:f["pos"]]
    if re.search(r"\b(?:def|class)\s+\w+\s*$", head):
        return None
    callee = extract_expr(head)
    if not callee:
        return None
    start = f["val_start"] if f["kw"] else f["arg_start"]
    return CallCtx(callee, f["commas"], f["kw"], f["kws"], text[start:].lstrip(),
                   ctx == "string", f["pos"])
