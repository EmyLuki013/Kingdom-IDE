"""Indexador de projeto Python.

Varre um diretório (e subdiretórios), analisa cada .py/.pyi com `ast` e guarda a
ESTRUTURA do código (classes, bases, métodos, atributos, funções, variáveis,
imports...) num banco em memória com cache incremental em disco.

É o equivalente "automático" de um arquivo de registro de API escrito à mão:
os dados vêm dos próprios arquivos-fonte do projeto.

Este módulo não depende de Qt (pode rodar em qualquer thread)."""
import ast
import gzip
import hashlib
import json
import os
import sys
import time
import tokenize
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional

CACHE_VERSION = 4
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 25_000
SOURCE_EXTS = (".py", ".pyi", ".pyw")

DEFAULT_IGNORE_DIRS = {
    "__pycache__", "node_modules", "venv", ".venv", "env", ".env", "site-packages",
    "build", "dist", ".tox", ".nox", ".eggs", "__pypackages__", "htmlcov",
}


# ======================================================================= modelo
@dataclass
class ParamInfo:
    name: str
    annotation: Optional[str] = None
    default: Optional[str] = None
    kind: str = "pos"            # pos | posonly | var | kwonly | kwvar

    def render(self):
        prefix = {"var": "*", "kwvar": "**"}.get(self.kind, "")
        s = prefix + self.name
        if self.annotation:
            s += f": {self.annotation}"
        if self.default is not None:
            s += (" = " if self.annotation else "=") + self.default
        return s


@dataclass
class AssignRec:
    """Uma atribuição `alvo = expr` (guardada como texto para inferência lazy)."""
    expr: str
    kind: str = "assign"         # assign | ann | unpack | for | with | except
    line: int = 0
    index: Optional[int] = None  # posição em desempacotamento / for com tupla
    ann: Optional[str] = None
    scope: Optional[str] = None  # método onde `self.x = ...` aparece


@dataclass
class ImportRec:
    kind: str                    # import | from
    module: str = ""
    name: Optional[str] = None
    asname: Optional[str] = None
    level: int = 0
    line: int = 0


@dataclass
class FunctionInfo:
    name: str
    params: List[ParamInfo] = field(default_factory=list)
    returns: Optional[str] = None
    doc: str = ""
    decorators: List[str] = field(default_factory=list)
    is_async: bool = False
    is_generator: bool = False
    line: int = 0
    end_line: int = 0
    return_exprs: List[str] = field(default_factory=list)
    locals: Dict[str, List[AssignRec]] = field(default_factory=dict)
    local_imports: Dict[str, ImportRec] = field(default_factory=dict)

    @property
    def deco_names(self):
        return {deco_head(d) for d in self.decorators}

    def has_deco(self, *names):
        return bool(self.deco_names & set(names))

    @property
    def is_property(self):
        return self.has_deco("property", "cached_property", "abstractproperty")

    @property
    def is_static(self):
        return self.has_deco("staticmethod")

    @property
    def is_classmethod(self):
        return self.has_deco("classmethod")

    def signature(self, drop_first=False):
        ps = self.params[1:] if drop_first and self.params else self.params
        out = f"({', '.join(p.render() for p in ps)})"
        if self.returns:
            out += f" -> {self.returns}"
        return out


@dataclass
class AttrInfo:
    name: str
    annotation: Optional[str] = None
    values: List[AssignRec] = field(default_factory=list)
    line: int = 0
    class_level: bool = True     # False = só aparece como self.x dentro de métodos
    doc: str = ""


@dataclass
class ClassInfo:
    name: str
    qualname: str = ""
    bases: List[str] = field(default_factory=list)
    keywords: Dict[str, str] = field(default_factory=dict)
    doc: str = ""
    decorators: List[str] = field(default_factory=list)
    methods: Dict[str, FunctionInfo] = field(default_factory=dict)
    attrs: Dict[str, AttrInfo] = field(default_factory=dict)
    classes: Dict[str, "ClassInfo"] = field(default_factory=dict)
    line: int = 0
    end_line: int = 0

    @property
    def deco_names(self):
        return {deco_head(d) for d in self.decorators}

    @property
    def is_dataclass(self):
        return "dataclass" in self.deco_names


@dataclass
class ModuleInfo:
    name: str                    # nome importável (cadeia de __init__.py)
    rel_name: str = ""           # nome relativo à raiz do projeto
    path: str = ""
    is_package: bool = False
    is_stub: bool = False
    doc: str = ""
    classes: Dict[str, ClassInfo] = field(default_factory=dict)
    functions: Dict[str, FunctionInfo] = field(default_factory=dict)
    variables: Dict[str, AttrInfo] = field(default_factory=dict)
    imports: Dict[str, ImportRec] = field(default_factory=dict)
    star_imports: List[ImportRec] = field(default_factory=list)
    all_names: Optional[List[str]] = None
    mtime_ns: int = 0
    size: int = 0
    partial: bool = False        # arquivo com erro de sintaxe (extração parcial)
    live: bool = False           # veio de um buffer aberto (não do disco)

    @property
    def import_name(self):
        return self.name if self.name != self.rel_name and self.is_package_member else self.rel_name

    is_package_member: bool = False


def deco_head(text):
    """'@a.b(x)' -> 'b'."""
    t = text.split("(", 1)[0].strip()
    return t.rsplit(".", 1)[-1]


# ----------------------------------------------------------- (de)serialização
def _d(cls, d):
    return cls(**d)


def _func_from(d):
    d = dict(d)
    d["params"] = [ParamInfo(**p) for p in d.get("params", [])]
    d["locals"] = {k: [AssignRec(**r) for r in v] for k, v in d.get("locals", {}).items()}
    d["local_imports"] = {k: ImportRec(**v) for k, v in d.get("local_imports", {}).items()}
    return FunctionInfo(**d)


def _attr_from(d):
    d = dict(d)
    d["values"] = [AssignRec(**r) for r in d.get("values", [])]
    return AttrInfo(**d)


def _class_from(d):
    d = dict(d)
    d["methods"] = {k: _func_from(v) for k, v in d.get("methods", {}).items()}
    d["attrs"] = {k: _attr_from(v) for k, v in d.get("attrs", {}).items()}
    d["classes"] = {k: _class_from(v) for k, v in d.get("classes", {}).items()}
    return ClassInfo(**d)


def module_from_dict(d):
    d = dict(d)
    d["classes"] = {k: _class_from(v) for k, v in d.get("classes", {}).items()}
    d["functions"] = {k: _func_from(v) for k, v in d.get("functions", {}).items()}
    d["variables"] = {k: _attr_from(v) for k, v in d.get("variables", {}).items()}
    d["imports"] = {k: ImportRec(**v) for k, v in d.get("imports", {}).items()}
    d["star_imports"] = [ImportRec(**v) for v in d.get("star_imports", [])]
    return ModuleInfo(**d)


# ============================================================ leitura / parse
def read_source(path):
    """Lê um arquivo-fonte respeitando o cookie de encoding. None se grande demais."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_FILE_BYTES:
        return None
    try:
        import io
        enc, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        return raw.decode(enc, errors="replace").lstrip("\ufeff")
    except (SyntaxError, LookupError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace").lstrip("\ufeff")


def parse_tolerant(source, max_fix=15):
    """ast.parse que neutraliza linhas com erro de sintaxe. -> (tree|None, parcial)"""
    lines = None
    for attempt in range(max_fix + 1):
        try:
            return ast.parse("\n".join(lines) if lines is not None else source), attempt > 0
        except SyntaxError as e:
            if lines is None:
                lines = source.split("\n")
            ln = (e.lineno or 0) - 1
            if not (0 <= ln < len(lines)):
                return None, True
            cur = lines[ln]
            new = cur[:len(cur) - len(cur.lstrip())] + "pass"
            if new == cur:
                new = ""
                if cur == "":
                    return None, True
            lines[ln] = new
        except (ValueError, RecursionError, MemoryError):
            return None, True
    return None, True


# ================================================================== extração
def _unparse(node, limit=300):
    try:
        s = ast.unparse(node)
    except Exception:
        return ""
    return s if len(s) <= limit else s[:limit]


def _doc(node):
    try:
        d = ast.get_docstring(node, clean=True) or ""
    except Exception:
        d = ""
    return d[:2500]


def _flatten(body):
    """Statements de um corpo, entrando em if/try/with/for/while (mas não em def/class)."""
    for st in body:
        yield st
        if isinstance(st, (ast.If, ast.For, ast.AsyncFor, ast.While)):
            yield from _flatten(st.body)
            yield from _flatten(st.orelse)
        elif isinstance(st, (ast.With, ast.AsyncWith)):
            yield from _flatten(st.body)
        elif isinstance(st, ast.Try) or st.__class__.__name__ == "TryStar":
            yield from _flatten(st.body)
            for h in st.handlers:
                yield from _flatten(h.body)
            yield from _flatten(st.orelse)
            yield from _flatten(st.finalbody)


def _iter_local_nodes(body):
    """Todos os nós do corpo de uma função, sem entrar em defs/classes/lambdas aninhados."""
    stack = list(reversed(body))
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(reversed(list(ast.iter_child_nodes(n))))


def _targets(target, value_expr, value_node, kind, line):
    """Gera (nome, AssignRec) para um alvo de atribuição."""
    if isinstance(target, ast.Name):
        yield target.id, AssignRec(value_expr, kind, line)
    elif isinstance(target, (ast.Tuple, ast.List)):
        elts = target.elts
        direct = isinstance(value_node, (ast.Tuple, ast.List)) and len(value_node.elts) == len(elts) \
            and not any(isinstance(e, ast.Starred) for e in value_node.elts)
        for i, e in enumerate(elts):
            if isinstance(e, ast.Name):
                if direct and kind == "assign":
                    yield e.id, AssignRec(_unparse(value_node.elts[i]), "assign", line)
                else:
                    yield e.id, AssignRec(value_expr, "unpack" if kind == "assign" else kind, line, i)


def _self_targets(target, selfname, value_expr, value_node, kind, line, scope, ann=None):
    """Alvos do tipo self.x = ... -> (attr, AssignRec)."""
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
            and target.value.id == selfname:
        yield target.attr, AssignRec(value_expr, "ann" if ann else kind, line, None, ann, scope)
    elif isinstance(target, (ast.Tuple, ast.List)):
        direct = isinstance(value_node, (ast.Tuple, ast.List)) and len(value_node.elts) == len(target.elts)
        for i, e in enumerate(target.elts):
            if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == selfname:
                if direct:
                    yield e.attr, AssignRec(_unparse(value_node.elts[i]), "assign", line, None, None, scope)
                else:
                    yield e.attr, AssignRec(value_expr, "unpack", line, i, None, scope)


def _import_rec(node, alias=None):
    if isinstance(node, ast.Import):
        return ImportRec("import", alias.name, None, alias.asname, 0, node.lineno)
    return ImportRec("from", node.module or "", alias.name, alias.asname, node.level or 0, node.lineno)


def _extract_function(node, cls_node_selfattrs=None):
    a = node.args
    params = []
    defaults = [None] * (len(a.posonlyargs) + len(a.args) - len(a.defaults)) + list(a.defaults)
    for i, arg in enumerate(a.posonlyargs + a.args):
        d = defaults[i]
        params.append(ParamInfo(arg.arg, _unparse(arg.annotation, 120) if arg.annotation else None,
                                _unparse(d, 80) if d is not None else None,
                                "posonly" if i < len(a.posonlyargs) else "pos"))
    if a.vararg:
        params.append(ParamInfo(a.vararg.arg, _unparse(a.vararg.annotation, 120) if a.vararg.annotation else None, None, "var"))
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):
        params.append(ParamInfo(arg.arg, _unparse(arg.annotation, 120) if arg.annotation else None,
                                _unparse(d, 80) if d is not None else None, "kwonly"))
    if a.kwarg:
        params.append(ParamInfo(a.kwarg.arg, _unparse(a.kwarg.annotation, 120) if a.kwarg.annotation else None, None, "kwvar"))

    fn = FunctionInfo(
        name=node.name, params=params,
        returns=_unparse(node.returns, 160) if node.returns else None,
        doc=_doc(node), decorators=[_unparse(d, 100) for d in node.decorator_list],
        is_async=isinstance(node, ast.AsyncFunctionDef),
        line=node.lineno, end_line=getattr(node, "end_lineno", node.lineno) or node.lineno)

    locs: Dict[str, List[AssignRec]] = {}
    self_attrs = []
    selfname = params[0].name if params and params[0].kind in ("pos", "posonly") else None
    for n in _iter_local_nodes(node.body):
        if isinstance(n, ast.Assign):
            expr = _unparse(n.value)
            for t in n.targets:
                for name, rec in _targets(t, expr, n.value, "assign", n.lineno):
                    locs.setdefault(name, []).append(rec)
                if selfname:
                    self_attrs += list(_self_targets(t, selfname, expr, n.value, "assign", n.lineno, node.name))
        elif isinstance(n, ast.AnnAssign):
            ann = _unparse(n.annotation, 160)
            expr = _unparse(n.value) if n.value is not None else ""
            if isinstance(n.target, ast.Name):
                locs.setdefault(n.target.id, []).append(AssignRec(expr, "ann", n.lineno, None, ann))
            elif selfname:
                self_attrs += list(_self_targets(n.target, selfname, expr, n.value, "assign", n.lineno, node.name, ann))
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            for name, rec in _targets(n.target, _unparse(n.iter), None, "for", n.lineno):
                locs.setdefault(name, []).append(rec)
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            for it in n.items:
                if isinstance(it.optional_vars, ast.Name):
                    locs.setdefault(it.optional_vars.id, []).append(
                        AssignRec(_unparse(it.context_expr), "with", n.lineno))
        elif isinstance(n, ast.ExceptHandler):
            if n.name and n.type is not None:
                locs.setdefault(n.name, []).append(AssignRec(_unparse(n.type), "except", n.lineno))
        elif isinstance(n, ast.NamedExpr) and isinstance(n.target, ast.Name):
            locs.setdefault(n.target.id, []).append(AssignRec(_unparse(n.value), "assign", n.lineno))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for al in n.names:
                if al.name != "*":
                    local = al.asname or (al.name.split(".")[0] if isinstance(n, ast.Import) else al.name)
                    fn.local_imports[local] = _import_rec(n, al)
        elif isinstance(n, ast.Return) and n.value is not None:
            e = _unparse(n.value)
            if e and e not in fn.return_exprs and len(fn.return_exprs) < 6:
                fn.return_exprs.append(e)
        elif isinstance(n, (ast.Yield, ast.YieldFrom)):
            fn.is_generator = True
    for name, recs in locs.items():
        recs.sort(key=lambda r: r.line)
        fn.locals[name] = recs[-8:]
    return fn, self_attrs


def _is_overload(fn):
    return fn.has_deco("overload")


def _add_method(methods, fn):
    old = methods.get(fn.name)
    if _is_overload(fn):
        if old is None:
            methods[fn.name] = fn
        return
    if old is not None and old.is_property and any(d.endswith((".setter", ".deleter", ".getter")) for d in fn.decorators):
        return                       # mantém o getter (que tem o tipo)
    methods[fn.name] = fn


def _extract_class(node, qual, module):
    ci = ClassInfo(
        name=node.name, qualname=qual, bases=[_unparse(b, 100) for b in node.bases],
        keywords={k.arg: _unparse(k.value, 80) for k in node.keywords if k.arg},
        doc=_doc(node), decorators=[_unparse(d, 100) for d in node.decorator_list],
        line=node.lineno, end_line=getattr(node, "end_lineno", node.lineno) or node.lineno)
    body = list(_flatten(node.body))
    for i, st in enumerate(body):
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn, self_attrs = _extract_function(st)
            _add_method(ci.methods, fn)
            for name, rec in self_attrs:
                at = ci.attrs.get(name)
                if at is None:
                    at = ci.attrs[name] = AttrInfo(name, None, [], rec.line, False)
                if rec.ann and not at.annotation:
                    at.annotation = rec.ann
                if len(at.values) < 6 and (rec.expr or rec.ann):
                    at.values.append(rec)
        elif isinstance(st, ast.ClassDef):
            ci.classes[st.name] = _extract_class(st, f"{qual}.{st.name}", module)
        elif isinstance(st, (ast.Assign, ast.AnnAssign)):
            nxt = body[i + 1] if i + 1 < len(body) else None
            doc = ""
            if isinstance(nxt, ast.Expr) and isinstance(getattr(nxt, "value", None), ast.Constant) \
                    and isinstance(nxt.value.value, str):
                doc = nxt.value.value.strip()[:400]
            _class_assign(ci, st, doc)
    # métodos com nomes de atributos (property) não devem ser sobrescritos por attrs
    for name in list(ci.attrs):
        if name in ci.methods and not ci.attrs[name].class_level:
            del ci.attrs[name]
    return ci


def _class_assign(ci, st, doc):
    if isinstance(st, ast.Assign):
        expr = _unparse(st.value)
        for t in st.targets:
            for name, rec in _targets(t, expr, st.value, "assign", st.lineno):
                at = ci.attrs.setdefault(name, AttrInfo(name, None, [], st.lineno, True, doc))
                at.class_level = True
                at.values.append(rec)
                if doc:
                    at.doc = doc
    else:
        if isinstance(st.target, ast.Name):
            at = ci.attrs.setdefault(st.target.id, AttrInfo(st.target.id, None, [], st.lineno, True, doc))
            at.class_level = True
            at.annotation = _unparse(st.annotation, 160)
            if st.value is not None:
                at.values.append(AssignRec(_unparse(st.value), "ann", st.lineno, None, at.annotation))
            if doc:
                at.doc = doc


def extract_module(source, path, name, rel_name, is_package_member=False):
    mod = ModuleInfo(name=name, rel_name=rel_name, path=path,
                     is_package=os.path.basename(path).startswith("__init__."),
                     is_stub=path.endswith(".pyi"), is_package_member=is_package_member)
    tree, partial = parse_tolerant(source)
    mod.partial = partial
    if tree is None:
        mod.partial = True
        return mod
    mod.doc = _doc(tree)
    body = list(_flatten(tree.body))
    for i, st in enumerate(body):
        if isinstance(st, (ast.Import, ast.ImportFrom)):
            for al in st.names:
                if isinstance(st, ast.ImportFrom) and al.name == "*":
                    mod.star_imports.append(ImportRec("from", st.module or "", "*", None, st.level or 0, st.lineno))
                    continue
                local = al.asname or (al.name.split(".")[0] if isinstance(st, ast.Import) else al.name)
                mod.imports[local] = _import_rec(st, al)
        elif isinstance(st, ast.ClassDef):
            mod.classes[st.name] = _extract_class(st, st.name, mod)
        elif isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn, _ = _extract_function(st)
            _add_method(mod.functions, fn)
        elif isinstance(st, (ast.Assign, ast.AnnAssign)):
            nxt = body[i + 1] if i + 1 < len(body) else None
            doc = ""
            if isinstance(nxt, ast.Expr) and isinstance(getattr(nxt, "value", None), ast.Constant) \
                    and isinstance(nxt.value.value, str):
                doc = nxt.value.value.strip()[:400]
            holder = ClassInfo("<module>")
            _class_assign(holder, st, doc)
            for k, v in holder.attrs.items():
                cur = mod.variables.get(k)
                if cur is None:
                    mod.variables[k] = v
                else:
                    cur.values += v.values
                    cur.annotation = cur.annotation or v.annotation
                if k == "__all__" and isinstance(st, ast.Assign) and isinstance(st.value, (ast.List, ast.Tuple)):
                    mod.all_names = [e.value for e in st.value.elts
                                     if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    return mod


# ================================================================ o índice
def _norm(p):
    return os.path.normcase(os.path.abspath(p))


def default_cache_dir():
    return Path(os.environ.get("KINGDOM_CACHE_DIR") or (Path.home() / ".kingdom_ide" / "index"))


class ProjectIndex:
    """Banco de dados da estrutura dos arquivos Python de um diretório."""

    def __init__(self, root, ignore_dirs=None, cache_dir=None):
        self.root = os.path.abspath(root)
        self.ignore_dirs = set(DEFAULT_IGNORE_DIRS) | set(ignore_dirs or ())
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.modules: Dict[str, ModuleInfo] = {}        # caminho normalizado -> módulo
        self.by_name: Dict[str, List[ModuleInfo]] = {}
        self.by_modpath: Dict[str, ModuleInfo] = {}
        self.symbols: list = []                          # (nome, kind, módulo) para auto-import
        self.overlay: set = set()                        # arquivos com buffer não salvo
        self.stats = {"files": 0, "classes": 0, "functions": 0, "errors": 0,
                      "scan_seconds": 0.0, "from_cache": 0, "parsed": 0, "scanned": False}
        self._lock = threading.RLock() if False else None
        self.version = 0                                  # incrementa a cada mudança

    # ----------------------------------------------------------- caminhos
    def _names_for(self, path):
        """(nome importável, nome relativo à raiz, é-membro-de-pacote)."""
        p = Path(path)
        stem = p.stem
        parts = []
        d = p.parent
        member = False
        while (d / "__init__.py").exists() or (d / "__init__.pyi").exists():
            parts.insert(0, d.name)
            member = True
            if d.parent == d:
                break
            d = d.parent
        pkg = parts + ([] if stem == "__init__" else [stem])
        try:
            rel = p.resolve().relative_to(Path(self.root).resolve()).with_suffix("")
            rparts = list(rel.parts)
        except (ValueError, OSError):
            rparts = [stem]
        if rparts and rparts[-1] == "__init__":
            rparts.pop()
        pkg_name = ".".join(pkg) or stem
        rel_name = ".".join(rparts) or stem
        return pkg_name, rel_name, member

    def _walk(self):
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            keep = []
            for d in dirnames:
                if d in self.ignore_dirs or d.startswith(".") or d.endswith(".egg-info"):
                    continue
                if os.path.exists(os.path.join(dirpath, d, "pyvenv.cfg")):
                    continue
                keep.append(d)
            dirnames[:] = sorted(keep)
            for f in sorted(filenames):
                if f.endswith(SOURCE_EXTS):
                    out.append(os.path.join(dirpath, f))
            if len(out) >= MAX_FILES:
                break
        return out

    # -------------------------------------------------------------- cache
    def cache_file(self):
        h = hashlib.sha1(_norm(self.root).encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / f"{h}.json.gz"

    def load_cache(self):
        f = self.cache_file()
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("v") != CACHE_VERSION or data.get("root") != self.root:
                return {}
            out = {}
            for path, ent in data.get("files", {}).items():
                try:
                    out[path] = (ent["m"], ent["s"], module_from_dict(ent["d"]))
                except Exception:
                    continue
            return out
        except (OSError, ValueError, KeyError, EOFError):
            return {}

    def save_cache(self):
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            files = {}
            for key, m in self.modules.items():
                if m.live or key in self.overlay:
                    continue
                files[m.path] = {"m": m.mtime_ns, "s": m.size, "d": asdict(m)}
            data = {"v": CACHE_VERSION, "root": self.root, "py": sys.version.split()[0], "files": files}
            tmp = self.cache_file().with_suffix(".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as fh:
                json.dump(data, fh, separators=(",", ":"))
            os.replace(tmp, self.cache_file())
            return True
        except OSError:
            return False

    def clear_cache(self):
        try:
            self.cache_file().unlink()
        except OSError:
            pass

    # --------------------------------------------------------------- scan
    def scan(self, force=False, progress=None, cancelled=None, use_cache=True):
        """Varre o diretório. Reaproveita do cache os arquivos que não mudaram."""
        t0 = time.time()
        cached = {} if (force or not use_cache) else (self._existing_entries() or self.load_cache())
        files = self._walk()
        total = len(files)
        new_modules: Dict[str, ModuleInfo] = {}
        parsed = reused = errors = 0
        for i, path in enumerate(files):
            if cancelled and cancelled():
                return False
            key = _norm(path)
            if key in self.overlay and key in self.modules:
                new_modules[key] = self.modules[key]
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            hit = cached.get(path) or cached.get(key)
            if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
                new_modules[key] = hit[2]
                reused += 1
            else:
                m = self._parse_file(path, st)
                if m is not None:
                    new_modules[key] = m
                    parsed += 1
                    errors += 1 if m.partial else 0
            if progress and (i % 20 == 0 or i == total - 1):
                progress(i + 1, total, path)
            if parsed and parsed % 8 == 0:
                time.sleep(0.001)          # cede a GIL para a interface
            if parsed and parsed % 250 == 0:
                self._publish(new_modules)
        self._publish(new_modules)
        self.stats.update(scan_seconds=round(time.time() - t0, 3), from_cache=reused,
                          parsed=parsed, scanned=True)
        if parsed or len(new_modules) != len(cached):
            self.save_cache()
        return True

    def _existing_entries(self):
        return {m.path: (m.mtime_ns, m.size, m) for m in self.modules.values() if not m.live}

    def _parse_file(self, path, st=None):
        src = read_source(path)
        if src is None:
            return None
        pkg, rel, member = self._names_for(path)
        try:
            m = extract_module(src, os.path.abspath(path), pkg, rel, member)
        except Exception:
            m = ModuleInfo(pkg, rel, os.path.abspath(path), partial=True)
        if st is not None:
            m.mtime_ns, m.size = st.st_mtime_ns, st.st_size
        return m

    # ------------------------------------------------ atualizações pontuais
    def update_file(self, path):
        """Relê um arquivo do disco (ex.: depois de salvar)."""
        key = _norm(path)
        self.overlay.discard(key)
        new = dict(self.modules)
        if not os.path.exists(path):
            new.pop(key, None)
        else:
            if not path.endswith(SOURCE_EXTS) or not _norm(path).startswith(_norm(self.root)):
                return False
            try:
                m = self._parse_file(path, os.stat(path))
            except OSError:
                return False
            if m is None:
                new.pop(key, None)
            else:
                new[key] = m
        self._publish(new)
        return True

    def update_source(self, path, source):
        """Usa o conteúdo de um buffer aberto (não salvo) no lugar do arquivo em disco."""
        if not path.endswith(SOURCE_EXTS) or not _norm(path).startswith(_norm(self.root)):
            return False
        pkg, rel, member = self._names_for(path)
        try:
            m = extract_module(source, os.path.abspath(path), pkg, rel, member)
        except Exception:
            return False
        m.live = True
        key = _norm(path)
        self.overlay.add(key)
        new = dict(self.modules)
        new[key] = m
        self._publish(new)
        return True

    def release_buffer(self, path):
        if _norm(path) in self.overlay:
            self.update_file(path)

    def _publish(self, modules):
        """Troca atômica dos dados e reconstrução dos mapas de busca."""
        by_name, by_modpath, symbols = {}, {}, []
        n_cls = n_fn = 0
        for m in modules.values():
            names = {m.name, m.rel_name}
            for n in names:
                by_name.setdefault(n, []).append(m)
            base = os.path.splitext(m.path)[0]
            if m.is_package:
                base = os.path.dirname(m.path)
            key = os.path.normcase(base)
            cur = by_modpath.get(key)
            if cur is None or (cur.is_stub is False and m.is_stub):   # .pyi tem precedência
                by_modpath[key] = m
            n_cls += sum(1 + len(c.classes) for c in m.classes.values())
            n_fn += len(m.functions) + sum(len(c.methods) for c in m.classes.values())
            for cn, c in m.classes.items():
                if not cn.startswith("_"):
                    symbols.append((cn, "class", m))
            for fn in m.functions:
                if not fn.startswith("_"):
                    symbols.append((fn, "function", m))
        self.by_name, self.by_modpath, self.symbols = by_name, by_modpath, symbols
        self.modules = modules
        self.stats.update(files=len(modules), classes=n_cls, functions=n_fn,
                          errors=sum(1 for m in modules.values() if m.partial))
        self.version += 1

    # ------------------------------------------------------------- consulta
    def get_by_path(self, path):
        return self.modules.get(_norm(path))

    def find_module(self, name, level=0, from_mod=None):
        """Resolve o nome de um módulo (absoluto ou relativo) para um ModuleInfo do projeto."""
        if level and from_mod is not None:
            base = os.path.dirname(from_mod.path)
            for _ in range(level - 1):
                base = os.path.dirname(base)
            target = os.path.join(base, *name.split(".")) if name else base
            return self.by_modpath.get(os.path.normcase(os.path.abspath(target)))
        if not name:
            return None
        cands = self.by_name.get(name)
        if cands:
            return self._closest(cands, from_mod)
        if from_mod is not None:        # import "script": irmão no mesmo diretório
            target = os.path.join(os.path.dirname(from_mod.path), *name.split("."))
            hit = self.by_modpath.get(os.path.normcase(os.path.abspath(target)))
            if hit:
                return hit
        # sufixo (ex.: src/engine/x.py importado como engine.x)
        last = name.split(".")
        suffix = "." + name
        for n, mods in self.by_name.items():
            if n.endswith(suffix) or (n == last[-1] and len(last) == 1):
                return self._closest(mods, from_mod)
        return None

    @staticmethod
    def _closest(cands, from_mod):
        if len(cands) == 1 or from_mod is None:
            return cands[0]
        def score(m):
            return len(os.path.commonprefix([os.path.dirname(m.path), os.path.dirname(from_mod.path)]))
        return max(cands, key=score)

    def submodule(self, mod, name):
        """Submódulo `name` de um pacote."""
        if mod.is_package:
            base = os.path.dirname(mod.path)
            hit = self.by_modpath.get(os.path.normcase(os.path.abspath(os.path.join(base, name))))
            if hit:
                return hit
        hit = self.by_name.get(f"{mod.name}.{name}") or self.by_name.get(f"{mod.rel_name}.{name}")
        return hit[0] if hit else None

    def submodules(self, mod):
        """Nomes de submódulos diretos de um pacote."""
        out = {}
        if not mod.is_package:
            return out
        base = os.path.normcase(os.path.dirname(mod.path))
        for m in self.modules.values():
            if m is mod:
                continue
            d = os.path.normcase(os.path.dirname(m.path))
            if m.is_package and os.path.normcase(os.path.dirname(d)) == base:
                out[os.path.basename(d)] = m
            elif not m.is_package and d == base:
                out[Path(m.path).stem] = m
        return out

    def import_name_for(self, target, from_path=None):
        """Nome a usar em `from X import Nome` para chegar em `target`."""
        if from_path and os.path.normcase(os.path.dirname(target.path)) == \
                os.path.normcase(os.path.dirname(os.path.abspath(from_path))) and not target.is_package:
            return Path(target.path).stem
        return target.name if target.is_package_member else target.rel_name

    def symbol_candidates(self, prefix, limit=60):
        p = prefix.lower()
        out = []
        for name, kind, mod in self.symbols:
            if name.lower().startswith(p):
                out.append((name, kind, mod))
                if len(out) >= limit:
                    break
        return out

    def describe(self):
        s = self.stats
        return (f"{s['files']} arquivos, {s['classes']} classes, {s['functions']} funções/métodos"
                f" ({s['scan_seconds']}s, {s['from_cache']} do cache)")


import threading  # noqa: E402  (usado por quem compartilha o índice entre threads)
