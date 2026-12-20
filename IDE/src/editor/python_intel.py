"""Inteligência Python: autocomplete e assinaturas.
Usa `jedi` se estiver instalado (recomendado: pip install jedi); caso contrário
usa um motor próprio baseado em `ast` + introspecção."""
import ast
import builtins
import importlib
import inspect
import keyword
import os
import pkgutil
import re
import sys
import threading
from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QObject, QThread, Signal, Slot, QCoreApplication

from .project_index import ProjectIndex, find_venv
from .project_infer import ProjectEngine
from .intel_common import (Completion, SignatureInfo, BLOCKED_MODULES as _BLOCKED, is_stdlib,
                           get_module, first_doc, safe_sig, kind_of, doc_loader,
                           members_of_object, extract_expr, analyze_call)


SNIPPETS = {
    "def": "def ${name}(${args}):\n    $0",
    "class": "class ${Name}:\n    def __init__(self):\n        $0",
    "ifmain": 'if __name__ == "__main__":\n    $0',
    "for": "for item in iterable:\n    $0",
    "while": "while condition:\n    $0",
    "try": "try:\n    $0\nexcept Exception as e:\n    pass",
    "with": "with open(path) as f:\n    $0",
    "if": "if condition:\n    $0",
}

_stdlib = is_stdlib
_first_line = first_doc
_sig = safe_sig
_kind_of = kind_of
_doc_loader = doc_loader
_members_of_object = members_of_object


# =============================================================== motor próprio
class _Ctx:
    def __init__(self, tree, line):
        self.tree = tree
        self.line = line
        self.chain = []
        self.classes = {}
        self.imports = {}       # alias -> module
        self.from_imports = {}  # nome -> (modulo, nome)
        self.functions = {}
        if tree is not None:
            self._find_chain(tree)
            for n in ast.walk(tree):
                if isinstance(n, ast.ClassDef):
                    self.classes.setdefault(n.name, n)
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.functions.setdefault(n.name, n)
                elif isinstance(n, ast.Import):
                    for a in n.names:
                        self.imports[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
                elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                    for a in n.names:
                        self.from_imports[a.asname or a.name] = (n.module, a.name)

    def _find_chain(self, node):
        for ch in ast.iter_child_nodes(node):
            end = getattr(ch, "end_lineno", None)
            if end is None or not hasattr(ch, "lineno"):
                continue
            if ch.lineno <= self.line <= end:
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    self.chain.append(ch)
                self._find_chain(ch)
                return

    @property
    def current_class(self):
        for n in reversed(self.chain):
            if isinstance(n, ast.ClassDef):
                return n
        return None

    @property
    def current_func(self):
        for n in reversed(self.chain):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return n
        return None


class _Scope(ast.NodeVisitor):
    def __init__(self):
        self.names = {}

    def visit_FunctionDef(self, n):
        self.names[n.name] = "function"
    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, n):
        self.names[n.name] = "class"

    def visit_Lambda(self, n):
        pass

    def visit_Import(self, n):
        for a in n.names:
            self.names[a.asname or a.name.split(".")[0]] = "module"

    def visit_ImportFrom(self, n):
        for a in n.names:
            if a.name != "*":
                self.names[a.asname or a.name] = ("import", n.module, a.name)

    def visit_Name(self, n):
        if isinstance(n.ctx, ast.Store):
            self.names.setdefault(n.id, "variable")

    def visit_ExceptHandler(self, n):
        if n.name:
            self.names.setdefault(n.name, "variable")
        self.generic_visit(n)


class BuiltinEngine:
    def __init__(self):
        self._top = None

    # ------------------------------------------------------------ utilidades
    def _get_module(self, name):
        return get_module(name)

    def _top_modules(self, path=None):
        if self._top is None:
            names = set(getattr(sys, "stdlib_module_names", ()))
            try:
                names |= {m.name for m in pkgutil.iter_modules()}
            except Exception:
                pass
            self._top = sorted(n for n in names if not n.startswith("_") and n not in _BLOCKED)
        names = list(self._top)
        if path:
            d = os.path.dirname(os.path.abspath(path))
            try:
                for f in os.listdir(d):
                    full = os.path.join(d, f)
                    if f.endswith(".py") and f != os.path.basename(path):
                        names.append(f[:-3])
                    elif os.path.isdir(full) and f.isidentifier():
                        names.append(f)
            except OSError:
                pass
        return sorted(set(names))

    def _parse(self, source, line):
        lines = source.split("\n")
        if line < len(lines):
            cur = lines[line]
            lines[line] = cur[:len(cur) - len(cur.lstrip())] + "pass"
        # tolera erros de sintaxe: neutraliza a linha problemática e tenta de novo
        for _ in range(12):
            try:
                return ast.parse("\n".join(lines))
            except SyntaxError as e:
                ln = (e.lineno or 0) - 1
                if not (0 <= ln < len(lines)):
                    return None
                cur = lines[ln]
                new = cur[:len(cur) - len(cur.lstrip())] + "pass"
                if new == cur:
                    return None
                lines[ln] = new
            except (ValueError, RecursionError):
                return None
        return None

    @staticmethod
    def _extract_expr(s):
        return extract_expr(s)

    # ------------------------------------------------------------- inferência
    def _infer(self, node, ctx, depth=0):
        if depth > 5 or node is None:
            return None
        T = ("pytype",)
        if isinstance(node, ast.Constant):
            v = node.value
            return ("pytype", type(v), True) if v is not None else None
        if isinstance(node, ast.JoinedStr):
            return ("pytype", str, True)
        if isinstance(node, (ast.List, ast.ListComp)):
            return ("pytype", list, True)
        if isinstance(node, (ast.Dict, ast.DictComp)):
            return ("pytype", dict, True)
        if isinstance(node, (ast.Set, ast.SetComp)):
            return ("pytype", set, True)
        if isinstance(node, ast.Tuple):
            return ("pytype", tuple, True)
        if isinstance(node, ast.Name):
            return self._infer_name(node.id, ctx, depth)
        if isinstance(node, ast.Call):
            t = self._infer(node.func, ctx, depth + 1)
            if t is None:
                return None
            if t[0] == "cls":
                return ("cls", t[1], True)
            if t[0] == "pytype" and inspect.isclass(t[1]) and not t[2]:
                return ("pytype", t[1], True)
            if t[0] == "func" and t[1].returns is not None:
                r = self._infer(t[1].returns, ctx, depth + 1)
                if r and r[0] == "cls":
                    return ("cls", r[1], True)
                if r and r[0] == "pytype" and not r[2]:
                    return ("pytype", r[1], True)
            return None
        if isinstance(node, ast.Attribute):
            base = self._infer(node.value, ctx, depth + 1)
            return self._member_type(base, node.attr, ctx, depth)
        return None

    def _infer_name(self, name, ctx, depth):
        cc = ctx.current_class
        if name in ("self", "cls") and cc is not None:
            return ("cls", cc, name == "self")
        fn = ctx.current_func
        if fn is not None:
            for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs:
                if a.arg == name and a.annotation is not None:
                    r = self._infer(a.annotation, ctx, depth + 1)
                    if r and r[0] == "cls":
                        return ("cls", r[1], True)
                    if r and r[0] == "pytype" and not r[2]:
                        return ("pytype", r[1], True)
        if name in ctx.imports:
            m = self._get_module(ctx.imports[name])
            return ("module", m) if m else None
        if name in ctx.from_imports:
            mod, nm = ctx.from_imports[name]
            m = self._get_module(mod)
            if m is not None and hasattr(m, nm):
                obj = getattr(m, nm)
                if inspect.ismodule(obj):
                    return ("module", obj)
                if inspect.isclass(obj):
                    return ("pytype", obj, False)
                return ("pyfunc", obj)
            return None
        # atribuições (última antes da linha atual)
        val = None
        for n in ast.walk(ctx.tree) if ctx.tree else []:
            if isinstance(n, ast.Assign) and n.lineno <= ctx.line + 1:
                for t in n.targets:
                    if isinstance(t, ast.Name) and t.id == name:
                        val = n.value
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) \
                    and n.target.id == name and n.lineno <= ctx.line + 1:
                r = self._infer(n.annotation, ctx, depth + 1)
                if r and r[0] == "cls":
                    return ("cls", r[1], True)
                if r and r[0] == "pytype" and not r[2]:
                    return ("pytype", r[1], True)
                val = n.value
            elif isinstance(n, ast.withitem) and isinstance(n.optional_vars, ast.Name) \
                    and n.optional_vars.id == name:
                val = n.context_expr
        if val is not None:
            return self._infer(val, ctx, depth + 1)
        if name in ctx.classes:
            return ("cls", ctx.classes[name], False)
        if name in ctx.functions:
            return ("func", ctx.functions[name], None)
        if name == "open":
            import io
            return ("pytype", io.TextIOWrapper, True)
        obj = getattr(builtins, name, None)
        if inspect.isclass(obj):
            return ("pytype", obj, False)
        if obj is not None:
            return ("pyfunc", obj)
        return None

    def _member_type(self, base, attr, ctx, depth):
        if base is None:
            return None
        k = base[0]
        if k == "cls":
            for n in self._class_chain(base[1], ctx):
                for st in n.body:
                    if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)) and st.name == attr:
                        return ("func", st, n)
                    if isinstance(st, ast.ClassDef) and st.name == attr:
                        return ("cls", st, False)
                for st in ast.walk(n):
                    if isinstance(st, ast.Assign):
                        for t in st.targets:
                            if isinstance(t, ast.Attribute) and t.attr == attr \
                                    and isinstance(t.value, ast.Name) and t.value.id == "self":
                                return self._infer(st.value, ctx, depth + 1)
            return None
        if k in ("module", "pytype"):
            obj = getattr(base[1], attr, None)
            if obj is None:
                return None
            if inspect.ismodule(obj):
                return ("module", obj)
            if inspect.isclass(obj):
                return ("pytype", obj, False)
            return ("pyfunc", obj)
        return None

    def _class_chain(self, cls, ctx, seen=None):
        seen = seen or set()
        if id(cls) in seen:
            return []
        seen.add(id(cls))
        out = [cls]
        for b in cls.bases:
            t = self._infer(b, ctx, 3)
            if t and t[0] == "cls":
                out += self._class_chain(t[1], ctx, seen)
        return out

    def _class_members(self, cls, ctx, instance):
        out = {}
        for n in reversed(self._class_chain(cls, ctx)):
            for st in n.body:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    decos = {getattr(d, "id", getattr(d, "attr", "")) for d in st.decorator_list}
                    kind = "property" if decos & {"property", "cached_property", "setter"} else "method"
                    out[st.name] = Completion(st.name, kind, 1, doc=self._fn_doc(st))
                elif isinstance(st, ast.ClassDef):
                    out[st.name] = Completion(st.name, "class", 1)
                elif isinstance(st, ast.Assign):
                    for t in st.targets:
                        if isinstance(t, ast.Name):
                            out[t.id] = Completion(t.id, "constant" if t.id.isupper() else "variable", 1)
                elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                    out[st.target.id] = Completion(st.target.id, "variable", 1)
            if instance:
                for st in ast.walk(n):
                    tg = []
                    if isinstance(st, ast.Assign):
                        tg = st.targets
                    elif isinstance(st, ast.AnnAssign):
                        tg = [st.target]
                    for t in tg:
                        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) \
                                and t.value.id == "self":
                            out.setdefault(t.attr, Completion(t.attr, "variable", 0))
        for b in cls.bases:
            t = self._infer(b, ctx, 3)
            if t and t[0] == "pytype":
                for k, v in _members_of_object(t[1], instance).items():
                    out.setdefault(k, v)
        return out

    @staticmethod
    def _fn_doc(fn):
        def load():
            args = ast.unparse(fn.args)
            ret = " -> " + ast.unparse(fn.returns) if fn.returns else ""
            return (f"{fn.name}({args}){ret}", ast.get_docstring(fn) or "")
        return load

    # --------------------------------------------------------------- complete
    def complete(self, source, line, col, path=None):
        lines = source.split("\n")
        cur = lines[line] if line < len(lines) else ""
        before = cur[:col]
        m = re.match(r"\s*from\s+([\w.]*)$", before)
        if m:
            return [Completion(n, "module", 2) for n in self._top_modules(path)]
        m = re.match(r"\s*from\s+([\w.]+)\s+import\s+(?:[\w\s,]*,\s*)?\w*$", before)
        if m:
            mod = self._get_module(m.group(1))
            if mod is None:
                return []
            items = _members_of_object(mod)
            if hasattr(mod, "__path__"):
                for sm in pkgutil.iter_modules(mod.__path__):
                    items.setdefault(sm.name, Completion(sm.name, "module", 2))
            return list(items.values())
        if re.match(r"\s*import\s+(?:[\w.]+\s*,\s*)*\w*$", before):
            return [Completion(n, "module", 2) for n in self._top_modules(path)]

        tree = self._parse(source, line)
        ctx = _Ctx(tree, line + 1)
        m = re.search(r"\.(\w*)$", before)
        if m:
            expr = self._extract_expr(before[:m.start()])
            if not expr:
                return []
            try:
                node = ast.parse(expr, mode="eval").body
            except SyntaxError:
                return []
            t = self._infer(node, ctx)
            return self._members_for(t, ctx)
        return self._names(source, ctx)

    def _members_for(self, t, ctx):
        if t is None:
            return []
        k = t[0]
        if k == "cls":
            return list(self._class_members(t[1], ctx, t[2]).values())
        if k == "module":
            items = _members_of_object(t[1])
            if hasattr(t[1], "__path__"):
                for sm in pkgutil.iter_modules(t[1].__path__):
                    items.setdefault(sm.name, Completion(sm.name, "module", 2))
            return list(items.values())
        if k == "pytype":
            return list(_members_of_object(t[1], t[2]).values())
        if k == "pyfunc":
            return list(_members_of_object(t[1], True).values())
        return []

    def _names(self, source, ctx):
        items = {}

        def add(c):
            old = items.get(c.name)
            if old is None or c.priority < old.priority:
                items[c.name] = c

        for kw in keyword.kwlist:
            add(Completion(kw, "keyword", 4))
        for name, body in SNIPPETS.items():
            add(Completion(name, "snippet", 5, insert=body))
        for name in dir(builtins):
            if name.startswith("_"):
                continue
            obj = getattr(builtins, name)
            add(Completion(name, _kind_of(obj, name), 3, doc=_doc_loader(obj, name)))

        def from_scope(body, prio):
            sc = _Scope()
            for st in body:
                sc.visit(st)
            for name, k in sc.names.items():
                if isinstance(k, tuple):
                    mod = self._get_module(k[1])
                    obj = getattr(mod, k[2], None) if mod else None
                    kind = _kind_of(obj, name) if obj is not None else \
                        ("class" if name[:1].isupper() else "variable")
                    add(Completion(name, kind, prio,
                                   doc=_doc_loader(obj, name) if obj is not None else None))
                else:
                    add(Completion(name, k, prio, doc=None))

        if ctx.tree is not None:
            from_scope(ctx.tree.body, 1)
            for node in ctx.chain:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    a = node.args
                    for arg in a.posonlyargs + a.args + a.kwonlyargs + \
                            ([a.vararg] if a.vararg else []) + ([a.kwarg] if a.kwarg else []):
                        add(Completion(arg.arg, "param", 0))
                    from_scope(node.body, 0)
                else:
                    from_scope(node.body, 0)
        else:
            for w in set(re.findall(r"\b[A-Za-z_]\w*\b", source)):
                if not keyword.iskeyword(w):
                    add(Completion(w, "variable", 2))
        return list(items.values())

    # -------------------------------------------------------------- assinatura
    def signature(self, source, line, col, path=None):
        lines = source.split("\n")
        text = "\n".join(lines[:line] + [lines[line][:col] if line < len(lines) else ""])[-3000:]
        depth, i, commas = 0, len(text) - 1, 0
        while i >= 0:
            ch = text[i]
            if ch in ")]}":
                depth += 1
            elif ch in "([{":
                if depth == 0:
                    if ch != "(":
                        return None
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                commas += 1
            i -= 1
        if i < 0:
            return None
        expr = self._extract_expr(text[:i])
        if not expr:
            return None
        try:
            node = ast.parse(expr, mode="eval").body
        except SyntaxError:
            return None
        tree = self._parse(source, line)
        ctx = _Ctx(tree, line + 1)
        t = self._infer(node, ctx)
        name = expr.split(".")[-1]
        params = None
        if t and t[0] == "func":
            fn = t[1]
            params = [ast.unparse(a) for a in self._params(fn)]
            if t[2] is not None and isinstance(node, ast.Attribute) and params \
                    and params[0].split(":")[0] in ("self", "cls"):
                params = params[1:]
        elif t and t[0] == "cls":
            for n in self._class_chain(t[1], ctx):
                init = next((s for s in n.body if isinstance(s, ast.FunctionDef)
                             and s.name == "__init__"), None)
                if init:
                    params = [ast.unparse(a) for a in self._params(init)][1:]
                    break
            name = t[1].name
            if params is None:
                params = []
        elif t and t[0] in ("pyfunc", "pytype"):
            sg = _sig(t[1])
            if sg:
                try:
                    params = [str(p) for p in inspect.signature(t[1]).parameters.values()]
                except (TypeError, ValueError):
                    params = None
        if params is None:
            return None
        return SignatureInfo(f"{name}({', '.join(params)})", params, commas)

    @staticmethod
    def _params(fn):
        a = fn.args
        out = list(a.posonlyargs) + list(a.args)
        return out + ([a.vararg] if a.vararg else []) + list(a.kwonlyargs) + \
            ([a.kwarg] if a.kwarg else [])


# ===================================================================== fachada
class PythonIntelligence:
    """Mescla: índice do projeto (classes/funções dos seus arquivos) + jedi (ou motor interno)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.builtin = BuiltinEngine()
        self.project = ProjectEngine(None)
        self.jedi_project = None
        self.jedi = None
        if not os.environ.get("KINGDOM_NO_JEDI"):
            try:
                import jedi
                self.jedi = jedi
            except Exception:
                self.jedi = None

    @property
    def backend(self):
        return "jedi" if self.jedi else "interno"

    def set_index(self, index):
        self.project.index = index
        self.project._live.clear()
        self.jedi_project = None
        if self.jedi and index is not None:
            venv = None
            if getattr(index, "use_venv", False):
                found = find_venv(index.root)          # só olha nomes de pastas (barato)
                venv = found[0] if found else None
            try:
                self.jedi_project = self.jedi.Project(path=index.root, environment_path=venv)
            except Exception:
                try:
                    self.jedi_project = self.jedi.Project(path=index.root)
                except Exception:
                    self.jedi_project = None

    # ------------------------------------------------------------ completar
    def complete(self, source, line, col, path=None):
        lines = source.split("\n")
        before = (lines[line] if line < len(lines) else "")[:col]
        after_dot = re.search(r"\.\w*$", before) is not None
        mine = []
        try:
            mine = self.project.complete(source, line, col, path)
        except Exception:
            mine = []
        base = self._base_complete(source, line, col, path, before, after_dot)
        return self._merge(mine, base)

    def _base_complete(self, source, line, col, path, before, after_dot):
        if self.jedi:
            try:
                items = self._jedi_complete(source, line, col, path, after_dot)
                if items:
                    if not after_dot and not re.match(r"\s*(from|import)\b", before):
                        names = {c.name for c in items}
                        items += [Completion(n, "snippet", 5, insert=b)
                                  for n, b in SNIPPETS.items() if n not in names]
                    return items
            except Exception:
                pass
        return self.builtin.complete(source, line, col, path)

    @staticmethod
    def _merge(mine, base):
        if not mine:
            return base
        base_names = {c.name for c in base}
        out = {}
        for c in mine:
            if c.auto_import and c.name in base_names:     # já visível no escopo
                continue
            out.setdefault(c.name, c)
        for c in base:
            if c.name not in out:
                out[c.name] = c
        return list(out.values())

    def _jedi_complete(self, source, line, col, path, after_dot):
        kinds = {"module": "module", "class": "class", "instance": "variable",
                 "function": "function", "param": "param", "path": "module",
                 "keyword": "keyword", "property": "property", "statement": "variable"}
        with self.lock:
            script = self.jedi.Script(code=source, path=path or None, project=self.jedi_project)
            comps = script.complete(line + 1, col)
            out = []
            for c in comps[:600]:
                kind = kinds.get(c.type, "variable")
                if kind == "function" and after_dot:
                    kind = "method"
                if kind == "variable" and c.name.isupper() and len(c.name) > 1:
                    kind = "constant"
                prio = {"param": 0, "keyword": 4}.get(kind, 1)
                if kind == "module":
                    prio = 2
                try:
                    if c.in_builtin_module() and kind in ("class", "function"):
                        prio = 3
                except Exception:
                    pass
                out.append(Completion(c.name, kind, prio, doc=self._jedi_doc(c)))
        return out

    def _jedi_doc(self, c):
        def load():
            if not self.lock.acquire(timeout=0.05):
                return ("", "")
            try:
                sigs = c.get_signatures()
                sig = sigs[0].to_string() if sigs else ""
                return (sig, (c.docstring(raw=True) or "")[:1200])
            except Exception:
                return ("", "")
            finally:
                self.lock.release()
        return load

    # ------------------------------------------------------------ assinatura
    def signature(self, source, line, col, path=None):
        try:
            info = self.project.signature(source, line, col, path)
            if info is not None:
                return info
        except Exception:
            pass
        if self.jedi:
            try:
                with self.lock:
                    script = self.jedi.Script(code=source, path=path or None, project=self.jedi_project)
                    sigs = script.get_signatures(line + 1, col)
                    if sigs:
                        s = sigs[0]
                        params = [p.to_string() for p in s.params]
                        label = f"{s.name}({', '.join(params)})"
                        idx = s.index if s.index is not None else 0
                        return SignatureInfo(label, params, idx)
            except Exception:
                pass
        try:
            return self.builtin.signature(source, line, col, path)
        except Exception:
            return None


# ========================================================== serviço em thread
class _Token:
    cancelled = False


class _Worker(QObject):
    done = Signal(object, str, int, object)

    def __init__(self, engine, latest):
        super().__init__()
        self.engine = engine
        self.latest = latest

    @Slot(object)
    def process(self, job):
        kind, owner, req, source, line, col, path = job
        if self.latest.get((id(owner), kind)) != req:
            return
        try:
            if kind == "complete":
                res = self.engine.complete(source, line, col, path)
            else:
                res = self.engine.signature(source, line, col, path)
        except Exception:
            res = [] if kind == "complete" else None
        self.done.emit(owner, kind, req, res)


class _IndexWorker(QObject):
    progress = Signal(int, int)
    finished = Signal(str)
    status = Signal(str)

    @Slot(object)
    def run(self, job):
        kind, index = job[0], job[1]
        try:
            if kind == "scan":
                force, token = job[2], job[3]
                self.status.emit("Indexando projeto…")
                ok = index.scan(force=force, progress=lambda d, t, p: self.progress.emit(d, t),
                                cancelled=lambda: token.cancelled)
                if ok:
                    self.finished.emit("Índice: " + index.describe())
            elif kind == "file":
                index.update_file(job[2])
            elif kind == "buffer":
                index.update_source(job[2], job[3])
            elif kind == "release":
                index.release_buffer(job[2])
            elif kind == "prefetch":
                if index.prefetch_imports(job[2]):
                    self.status.emit("Índice: " + index.describe())
            elif kind == "clear":
                index.clear_cache()
                if index.external:
                    index.external.clear_disk()
                    index.external.clear_memory()
                self.status.emit("Cache do índice removido")
        except Exception as e:                      # nunca derrubar a thread
            self.status.emit(f"Erro no índice: {e}")


class IntelService(QObject):
    completionsReady = Signal(object, int, object)
    signatureReady = Signal(object, int, object)
    indexStatus = Signal(str)           # mensagens para a barra de status
    indexProgress = Signal(int, int)
    _job = Signal(object)
    _index_job = Signal(object)

    def __init__(self):
        super().__init__()
        self.engine = PythonIntelligence()
        self.index = None
        self.use_venv = True
        self._last_prefetch = ""
        self._token = _Token()
        self._latest = {}
        self._thread = QThread()
        self._worker = _Worker(self.engine, self._latest)
        self._worker.moveToThread(self._thread)
        self._job.connect(self._worker.process)
        self._worker.done.connect(self._on_done)
        self._thread.start()
        # índice em outra thread (não atrapalha o autocomplete)
        self._ithread = QThread()
        self._iworker = _IndexWorker()
        self._iworker.moveToThread(self._ithread)
        self._index_job.connect(self._iworker.run)
        self._iworker.progress.connect(self.indexProgress)
        self._iworker.finished.connect(self.indexStatus)
        self._iworker.finished.connect(self._after_scan)
        self._iworker.status.connect(self.indexStatus)
        self._ithread.start(QThread.Priority.LowPriority)
        app = QCoreApplication.instance()
        if app:
            app.aboutToQuit.connect(self.shutdown)

    # ------------------------------------------------------------ completar
    def request(self, kind, owner, req, source, line, col, path):
        self._latest[(id(owner), kind)] = req
        self._job.emit((kind, owner, req, source, line, col, path))

    def _on_done(self, owner, kind, req, res):
        (self.completionsReady if kind == "complete" else self.signatureReady).emit(owner, req, res)

    # --------------------------------------------------------------- índice
    @property
    def root(self):
        return self.index.root if self.index else None

    def set_project_root(self, root, force=False):
        """Define o diretório a ser indexado (None desliga o índice)."""
        root = os.path.abspath(str(root)) if root else None
        if root and not os.path.isdir(root):
            root = None
        if root == self.root and not force:
            return
        self._token.cancelled = True
        self._token = _Token()
        if root is None:
            self.index = None
            self.engine.set_index(None)
            self.indexStatus.emit("")
            return
        self.index = ProjectIndex(root, use_venv=self.use_venv)
        self.index.on_event = self.indexStatus.emit      # "venv: analisando X…" (thread-safe)
        self.engine.set_index(self.index)
        self._index_job.emit(("scan", self.index, force, self._token))

    def set_use_venv(self, flag):
        """Liga/desliga a indexação (sob demanda) dos pacotes do venv do projeto."""
        flag = bool(flag)
        if flag != self.use_venv:
            self.use_venv = flag
            if self.root:
                self.set_project_root(self.root, force=True)

    def prefetch(self, source):
        """Pede para carregar (em segundo plano) os pacotes do venv importados neste código."""
        self._last_prefetch = source
        if self.index is not None and self.use_venv:
            self._index_job.emit(("prefetch", self.index, source))

    def _after_scan(self, _msg):
        if self._last_prefetch:          # o venv só é descoberto durante o scan
            self.prefetch(self._last_prefetch)

    def reindex(self):
        if self.root:
            self.set_project_root(self.root, force=True)

    def clear_cache(self):
        if self.index:
            self._index_job.emit(("clear", self.index))

    def update_file(self, path):
        if self.index and path:
            self._index_job.emit(("file", self.index, path))

    def update_buffer(self, path, source):
        if self.index and path:
            self._index_job.emit(("buffer", self.index, path, source))

    def release_buffer(self, path):
        if self.index and path:
            self._index_job.emit(("release", self.index, path))

    def shutdown(self):
        self._token.cancelled = True
        for t in (self._thread, self._ithread):
            t.quit()
        for t in (self._thread, self._ithread):
            t.wait(2000)


_service = None


def intel_service():
    global _service
    if _service is None:
        _service = IntelService()
    return _service
