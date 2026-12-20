"""Inferência de tipos sobre o ProjectIndex + geração de sugestões, assinaturas e
valores de parâmetros. Sem dependência de Qt."""
import ast
import inspect
import os
import re
from functools import lru_cache
from typing import List, Optional

from .intel_common import (Completion, SignatureInfo, analyze_call, extract_expr, get_module,
                           members_of_object, first_doc, safe_sig)
from .project_index import (ClassInfo, FunctionInfo, ModuleInfo, ParamInfo, ProjectIndex,
                            extract_module, parse_tolerant, AttrInfo)
from .python_lexer import lex_line

MAX_DEPTH = 14


# ============================================================ tipos inferidos
class T:
    __slots__ = ()


class Inst(T):
    __slots__ = ("cls", "mod")
    def __init__(self, cls, mod): self.cls, self.mod = cls, mod


class Cls(T):
    __slots__ = ("cls", "mod")
    def __init__(self, cls, mod): self.cls, self.mod = cls, mod


class ModT(T):
    __slots__ = ("mod",)
    def __init__(self, mod): self.mod = mod


class FuncT(T):
    __slots__ = ("fn", "mod", "owner", "via", "via_mod", "bound")
    def __init__(self, fn, mod, owner=None, via=None, bound=False, via_mod=None):
        self.fn, self.mod, self.owner, self.via, self.bound = fn, mod, owner, via, bound
        self.via_mod = via_mod or mod


class SuperT(T):
    __slots__ = ("cls", "mod")
    def __init__(self, cls, mod): self.cls, self.mod = cls, mod


class SeqT(T):
    __slots__ = ("kind", "elem", "key", "items")
    def __init__(self, kind, elem=None, key=None, items=None):
        self.kind, self.elem, self.key, self.items = kind, elem, key, items


class SeqMeth(T):
    __slots__ = ("seq", "name")
    def __init__(self, seq, name): self.seq, self.name = seq, name


class ExtT(T):
    """Objeto Python real (stdlib / já carregado).
    inst=False: obj é o próprio módulo/classe/função. inst=True: instância de obj (uma classe)."""
    __slots__ = ("obj", "inst")
    def __init__(self, obj, inst=False): self.obj, self.inst = obj, inst


class Ctx:
    __slots__ = ("mod", "cls", "fn", "line")
    def __init__(self, mod, cls=None, fn=None, line=None):
        self.mod, self.cls, self.fn, self.line = mod, cls, fn, line


class Member:
    __slots__ = ("name", "kind", "info", "owner", "owner_mod", "depth")
    def __init__(self, name, kind, info, owner, owner_mod, depth):
        self.name, self.kind, self.info = name, kind, info
        self.owner, self.owner_mod, self.depth = owner, owner_mod, depth


class CallableInfo:
    def __init__(self, name, params, doc, ctx, extra=""):
        self.name, self.params, self.doc, self.ctx, self.extra = name, params, doc, ctx, extra


_SEQ_BUILTIN = {"list": list, "dict": dict, "set": set, "tuple": tuple, "frozenset": frozenset}
_LIST_LIKE = {"List", "list", "Sequence", "Iterable", "Iterator", "Collection", "MutableSequence",
              "Deque", "deque", "Generator", "AsyncIterator", "AsyncGenerator"}
_SET_LIKE = {"Set", "set", "FrozenSet", "frozenset", "MutableSet", "AbstractSet"}
_DICT_LIKE = {"Dict", "dict", "Mapping", "MutableMapping", "DefaultDict", "defaultdict",
              "OrderedDict", "Counter"}


@lru_cache(maxsize=4096)
def parse_expr(text):
    try:
        return ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        return None


def _head(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _short(text, n=48):
    return text if len(text) <= n else text[:n - 1] + "…"


# ================================================================= o motor
class Resolver:
    def __init__(self, index: ProjectIndex):
        self.index = index
        self._visiting = set()
        self._mro_cache = {}

    # ---------------------------------------------------------- utilidades
    def rel(self, mod):
        ext = self.index.external
        if mod.external and ext is not None:
            return "[venv] " + ext.site_rel(mod.path)
        try:
            return os.path.relpath(mod.path, self.index.root).replace("\\", "/")
        except ValueError:
            return mod.path

    def _wrap_ext(self, obj):
        if inspect.ismodule(obj) or inspect.isclass(obj) or callable(obj):
            return ExtT(obj, False)
        return ExtT(type(obj), True)

    def instance_of(self, t):
        if isinstance(t, Cls):
            return Inst(t.cls, t.mod)
        if isinstance(t, ExtT) and not t.inst and inspect.isclass(t.obj):
            if t.obj is object or t.obj.__name__ in ("Any",):
                return None
            return ExtT(t.obj, True)
        if isinstance(t, (Inst, SeqT)):
            return t
        return None

    # ------------------------------------------------------ módulos/imports
    def resolve_import(self, rec, mod):
        key = ("imp", mod.path, rec.line, rec.module, rec.name, rec.asname)
        if key in self._visiting:
            return None
        self._visiting.add(key)
        try:
            idx = self.index
            if rec.kind == "import":
                name = rec.module if rec.asname else rec.module.split(".")[0]
                target = idx.find_module(name, 0, mod)
                if target:
                    return ModT(target)
                ext = get_module(name)
                return ExtT(ext, False) if ext is not None else None
            src = idx.find_module(rec.module, rec.level, mod) if (rec.module or rec.level) else None
            if src is not None:
                sym = self._module_symbol(src, rec.name, 0)
                if sym is not None:
                    return sym
                sub = idx.submodule(src, rec.name)
                return ModT(sub) if sub else None
            if rec.level:
                sub = idx.find_module(rec.name, rec.level, mod)
                return ModT(sub) if sub else None
            ext = get_module(rec.module)
            if ext is None:
                return None
            obj = getattr(ext, rec.name, None)
            if obj is None:
                sub = get_module(f"{rec.module}.{rec.name}")
                return ExtT(sub, False) if sub is not None else None
            return self._wrap_ext(obj)
        finally:
            self._visiting.discard(key)

    def _module_symbol(self, mod, name, depth):
        if name in mod.classes:
            return Cls(mod.classes[name], mod)
        if name in mod.functions:
            return FuncT(mod.functions[name], mod)
        if name in mod.variables:
            return self.var_type(mod.variables[name], mod, None)
        if name in mod.imports:
            return self.resolve_import(mod.imports[name], mod)
        if depth < 6:
            for st in mod.star_imports:
                src = self.index.find_module(st.module, st.level, mod)
                if src is not None and src is not mod and not name.startswith("_"):
                    t = self._module_symbol(src, name, depth + 1)
                    if t is not None:
                        return t
        return None

    # ----------------------------------------------------------- variáveis
    def var_type(self, attr: AttrInfo, mod, cls) -> Optional[T]:
        if attr.annotation:
            t = self.ann_type(parse_expr(attr.annotation), Ctx(mod, cls))
            if t is not None:
                return t
        for rec in attr.values:
            t = self.eval_rec(rec, Ctx(mod, cls, cls.methods.get(rec.scope) if (cls and rec.scope) else None, rec.line))
            if t is not None:
                return t
        return None

    def eval_rec(self, rec, ctx):
        key = ("rec", id(rec))
        if key in self._visiting:
            return None
        self._visiting.add(key)
        try:
            if rec.ann:
                t = self.ann_type(parse_expr(rec.ann), ctx)
                if t is not None:
                    return t
            if not rec.expr:
                return None
            node = parse_expr(rec.expr)
            if node is None:
                return None
            sub = Ctx(ctx.mod, ctx.cls, ctx.fn, (rec.line - 1) if rec.line else None)
            t = self.infer(node, sub)
            k = rec.kind
            if k in ("assign", "ann"):
                return t
            if k == "unpack":
                return self.element_at(t, rec.index)
            if k == "for":
                e = self.iter_elem(t)
                return self.element_at(e, rec.index) if rec.index is not None else e
            if k == "with":
                return self.enter_type(t)
            if k == "except":
                if isinstance(t, SeqT) and t.items:
                    t = t.items[0]
                return self.instance_of(t)
            return None
        finally:
            self._visiting.discard(key)

    def element_at(self, t, i):
        if isinstance(t, SeqT):
            if t.items is not None and i is not None and i < len(t.items):
                return t.items[i]
            return t.elem
        return None

    def iter_elem(self, t):
        if isinstance(t, SeqT):
            return t.key if (t.kind == "dict" and t.key is not None) else t.elem
        if isinstance(t, Inst):
            mem = self.find_member(t.cls, t.mod, "__iter__")
            if mem and mem.kind == "method":
                r = self.ann_type(parse_expr(mem.info.returns), Ctx(mem.owner_mod, mem.owner)) if mem.info.returns else None
                if isinstance(r, SeqT):
                    return r.elem
        return None

    def enter_type(self, t):
        if isinstance(t, Inst):
            mem = self.find_member(t.cls, t.mod, "__enter__")
            if mem and mem.kind == "method":
                if mem.info.returns:
                    r = self.ann_type(parse_expr(mem.info.returns), Ctx(mem.owner_mod, mem.owner))
                    if r is not None:
                        return r
                for e in mem.info.return_exprs:
                    if e == "self":
                        return t
                    r = self.infer(parse_expr(e), Ctx(mem.owner_mod, mem.owner, mem.info))
                    if r is not None:
                        return r
                return t
        return None

    # ------------------------------------------------------------ anotações
    def ann_type(self, node, ctx, depth=0):
        if node is None or depth > 6:
            return None
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return self.ann_type(parse_expr(node.value), ctx, depth + 1)
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.ann_type(node.left, ctx, depth + 1) or self.ann_type(node.right, ctx, depth + 1)
        if isinstance(node, (ast.Name, ast.Attribute)):
            if _head(node) == "Self" and ctx.cls is not None:
                return Inst(ctx.cls, ctx.mod)
            if _head(node) in ("Any", "object", "None"):
                return None
            return self.instance_of(self.infer(node, Ctx(ctx.mod, ctx.cls, None, None), depth + 1))
        if isinstance(node, ast.Subscript):
            h = _head(node.value)
            sl = node.slice
            elts = sl.elts if isinstance(sl, ast.Tuple) else [sl]
            if h in ("Optional", "ClassVar", "Final", "Annotated", "Required", "NotRequired",
                     "InitVar", "ReadOnly"):
                return self.ann_type(elts[0], ctx, depth + 1)
            if h == "Union":
                for e in elts:
                    if isinstance(e, ast.Constant) and e.value is None:
                        continue
                    t = self.ann_type(e, ctx, depth + 1)
                    if t is not None:
                        return t
                return None
            if h in _LIST_LIKE:
                return SeqT("list", self.ann_type(elts[0], ctx, depth + 1))
            if h in _SET_LIKE:
                return SeqT("set", self.ann_type(elts[0], ctx, depth + 1))
            if h in ("Tuple", "tuple"):
                if len(elts) == 2 and isinstance(elts[1], ast.Constant) and elts[1].value is Ellipsis:
                    return SeqT("tuple", self.ann_type(elts[0], ctx, depth + 1))
                return SeqT("tuple", None, None, [self.ann_type(e, ctx, depth + 1) for e in elts])
            if h in _DICT_LIKE:
                k = self.ann_type(elts[0], ctx, depth + 1)
                v = self.ann_type(elts[1], ctx, depth + 1) if len(elts) > 1 else None
                return SeqT("dict", v, k)
            if h in ("Type", "type"):
                t = self.infer(elts[0], Ctx(ctx.mod, ctx.cls), depth + 1)
                return t if isinstance(t, (Cls, ExtT)) else None
            if h == "Literal":
                e = elts[0]
                return ExtT(type(e.value), True) if isinstance(e, ast.Constant) and e.value is not None else None
            if h == "Callable":
                return None
            return self.ann_type(node.value, ctx, depth + 1)
        return None

    # ----------------------------------------------------------- inferência
    def infer(self, node, ctx, depth=0) -> Optional[T]:
        if node is None or depth > MAX_DEPTH:
            return None
        fn = getattr(self, "_i_" + type(node).__name__, None)
        return fn(node, ctx, depth + 1) if fn else None

    def _i_Constant(self, n, ctx, d):
        return ExtT(type(n.value), True) if n.value is not None and n.value is not Ellipsis else None

    def _i_JoinedStr(self, n, ctx, d):
        return ExtT(str, True)

    def _i_List(self, n, ctx, d):
        return SeqT("list", self.infer(n.elts[0], ctx, d) if n.elts else None)

    def _i_Set(self, n, ctx, d):
        return SeqT("set", self.infer(n.elts[0], ctx, d) if n.elts else None)

    def _i_Tuple(self, n, ctx, d):
        return SeqT("tuple", None, None, [self.infer(e, ctx, d) for e in n.elts[:12]])

    def _i_Dict(self, n, ctx, d):
        k = self.infer(n.keys[0], ctx, d) if n.keys and n.keys[0] is not None else None
        v = self.infer(n.values[0], ctx, d) if n.values else None
        return SeqT("dict", v, k)

    def _comp_elem(self, n, ctx, d):
        elt = n.elt
        for g in n.generators:
            if isinstance(g.target, ast.Name) and isinstance(elt, ast.Name) and elt.id == g.target.id:
                return self.iter_elem(self.infer(g.iter, ctx, d))
        return self.infer(elt, ctx, d)

    def _i_ListComp(self, n, ctx, d):
        return SeqT("list", self._comp_elem(n, ctx, d))

    def _i_GeneratorExp(self, n, ctx, d):
        return SeqT("list", self._comp_elem(n, ctx, d))

    def _i_SetComp(self, n, ctx, d):
        return SeqT("set", self._comp_elem(n, ctx, d))

    def _i_DictComp(self, n, ctx, d):
        return SeqT("dict", self.infer(n.value, ctx, d), self.infer(n.key, ctx, d))

    def _i_IfExp(self, n, ctx, d):
        return self.infer(n.body, ctx, d) or self.infer(n.orelse, ctx, d)

    def _i_BoolOp(self, n, ctx, d):
        for v in n.values:
            t = self.infer(v, ctx, d)
            if t is not None:
                return t
        return None

    def _i_Await(self, n, ctx, d):
        return self.infer(n.value, ctx, d)

    def _i_NamedExpr(self, n, ctx, d):
        return self.infer(n.value, ctx, d)

    def _i_UnaryOp(self, n, ctx, d):
        return ExtT(bool, True) if isinstance(n.op, ast.Not) else self.infer(n.operand, ctx, d)

    def _i_Compare(self, n, ctx, d):
        return ExtT(bool, True)

    def _i_BinOp(self, n, ctx, d):
        return self.infer(n.left, ctx, d) or self.infer(n.right, ctx, d)

    def _i_Name(self, n, ctx, d):
        return self.resolve_name(n.id, ctx, d)

    def _i_Attribute(self, n, ctx, d):
        base = self.infer(n.value, ctx, d)
        return self.member_type(base, n.attr, d) if base is not None else None

    def _i_Subscript(self, n, ctx, d):
        base = self.infer(n.value, ctx, d)
        if isinstance(base, SeqT):
            if base.kind == "tuple" and base.items is not None and isinstance(n.slice, ast.Constant) \
                    and isinstance(n.slice.value, int) and -len(base.items) <= n.slice.value < len(base.items):
                return base.items[n.slice.value]
            if isinstance(n.slice, ast.Slice):
                return base
            return base.elem
        if isinstance(base, Inst):
            mem = self.find_member(base.cls, base.mod, "__getitem__")
            if mem and mem.kind == "method" and mem.info.returns:
                return self.ann_type(parse_expr(mem.info.returns), Ctx(mem.owner_mod, mem.owner))
        if isinstance(base, Cls):      # Generic[T]
            return base
        return None

    def _i_Call(self, n, ctx, d):
        f = n.func
        if isinstance(f, ast.Name) and f.id == "super" and not n.args and ctx.cls is not None:
            return SuperT(ctx.cls, ctx.mod)
        callee = self.infer(f, ctx, d)
        return self.call_result(callee, d)

    def call_result(self, callee, d=0):
        if isinstance(callee, Cls):
            return Inst(callee.cls, callee.mod)
        if isinstance(callee, ExtT):
            if inspect.isclass(callee.obj) and not callee.inst:
                return ExtT(callee.obj, True)
            return None
        if isinstance(callee, FuncT):
            return self.return_type(callee, d)
        if isinstance(callee, SeqMeth):
            s, nme = callee.seq, callee.name
            if nme in ("get", "pop", "setdefault", "popitem") and s.kind in ("dict", "list"):
                return s.elem
            if nme == "values":
                return SeqT("list", s.elem)
            if nme == "keys":
                return SeqT("list", s.key)
            if nme == "items":
                return SeqT("list", SeqT("tuple", None, None, [s.key, s.elem]))
            if nme in ("copy",):
                return s
            return None
        if isinstance(callee, Inst):
            mem = self.find_member(callee.cls, callee.mod, "__call__")
            if mem and mem.kind == "method":
                return self.return_type(FuncT(mem.info, mem.owner_mod, mem.owner, callee.cls, True, callee.mod), d)
        return None

    def return_type(self, f: FuncT, d=0):
        key = ("ret", f.mod.path, f.fn.name, f.fn.line)
        if key in self._visiting:
            return None
        self._visiting.add(key)
        try:
            ctx = Ctx(f.mod, f.owner, f.fn, None)
            if f.fn.returns:
                node = parse_expr(f.fn.returns)
                if isinstance(node, ast.Name) and node.id == "Self" and f.via is not None:
                    return Inst(f.via, f.via_mod)
                t = self.ann_type(node, ctx)
                if t is not None or f.fn.returns.strip() == "None":
                    return t
            if f.fn.is_generator:
                return None
            for e in f.fn.return_exprs:
                nd = parse_expr(e)
                if nd is None:
                    continue
                t = self.infer(nd, ctx, MAX_DEPTH - 6)
                if f.via is not None and t is not None:     # self / cls / cls(...) seguem a classe de acesso
                    if isinstance(nd, ast.Name) and nd.id == "self":
                        t = Inst(f.via, f.via_mod)
                    elif isinstance(nd, ast.Name) and nd.id == "cls":
                        t = Cls(f.via, f.via_mod)
                    elif isinstance(nd, ast.Call) and isinstance(nd.func, ast.Name) and nd.func.id == "cls":
                        t = Inst(f.via, f.via_mod)
                if t is not None:
                    return t
            return None
        finally:
            self._visiting.discard(key)

    # ---------------------------------------------------------- nomes
    def resolve_name(self, name, ctx, d=0):
        fn = ctx.fn
        if fn is not None:
            recs = [r for r in fn.locals.get(name, []) if ctx.line is None or r.line <= ctx.line]
            for r in reversed(recs):
                t = self.eval_rec(r, ctx)
                if t is not None:
                    return t
            for i, p in enumerate(fn.params):
                if p.name != name:
                    continue
                if i == 0 and ctx.cls is not None and not fn.is_static and p.kind in ("pos", "posonly"):
                    return Cls(ctx.cls, ctx.mod) if fn.is_classmethod else Inst(ctx.cls, ctx.mod)
                if p.annotation:
                    t = self.ann_type(parse_expr(p.annotation), ctx)
                    if p.kind == "var":
                        return SeqT("tuple", t)
                    if p.kind == "kwvar":
                        return SeqT("dict", t, ExtT(str, True))
                    if t is not None:
                        return t
                if p.kind == "var":
                    return SeqT("tuple")
                if p.kind == "kwvar":
                    return SeqT("dict")
                if p.default is not None and p.default != "None":
                    nd = parse_expr(p.default)
                    if nd is not None:
                        return self.infer(nd, Ctx(ctx.mod), d)
                break
            if name in fn.local_imports:
                return self.resolve_import(fn.local_imports[name], ctx.mod)
        if fn is None and ctx.cls is not None and name in ctx.cls.attrs:
            return self.var_type(ctx.cls.attrs[name], ctx.mod, ctx.cls)
        t = self._module_symbol(ctx.mod, name, 0)
        if t is not None:
            return t
        import builtins
        obj = getattr(builtins, name, None)
        if obj is not None:
            return self._wrap_ext(obj)
        return None

    # ----------------------------------------------------------- classes
    def resolve_base(self, text, mod):
        node = parse_expr(text)
        while isinstance(node, ast.Subscript):
            node = node.value
        if node is None:
            return None
        return self.infer(node, Ctx(mod))

    def mro(self, cls, mod):
        key = (mod.path, cls.qualname, id(cls))
        hit = self._mro_cache.get(key)
        if hit is not None:
            return hit
        order, ext, seen = [], [], set()

        def visit(c, m, depth):
            k = (m.path, c.qualname)
            if k in seen or depth > 12:
                return
            seen.add(k)
            order.append((c, m))
            for b in c.bases:
                t = self.resolve_base(b, m)
                if isinstance(t, Cls):
                    visit(t.cls, t.mod, depth + 1)
                elif isinstance(t, ExtT) and inspect.isclass(t.obj) and t.obj not in ext \
                        and t.obj is not object:
                    ext.append(t.obj)
        visit(cls, mod, 0)
        self._mro_cache[key] = (order, ext)
        return order, ext

    def is_enum(self, cls, mod):
        import enum
        order, ext = self.mro(cls, mod)
        return any(issubclass(e, enum.Enum) for e in ext if inspect.isclass(e))

    def collect_members(self, cls, mod, instance, skip_first=False):
        order, ext = self.mro(cls, mod)
        out = {}
        enum = self.is_enum(cls, mod)
        for depth, (c, m) in enumerate(order):
            if skip_first and depth == 0:
                continue
            for name, fn in c.methods.items():
                if name not in out:
                    out[name] = Member(name, "property" if fn.is_property else "method", fn, c, m, depth)
            for name, at in c.attrs.items():
                if name in out or (not instance and not at.class_level):
                    continue
                kind = "enum" if (enum and at.class_level and not name.startswith("_")) else "attr"
                out[name] = Member(name, kind, at, c, m, depth)
            for name, nc in c.classes.items():
                out.setdefault(name, Member(name, "class", nc, c, m, depth))
        return out, ext

    def find_member(self, cls, mod, name, skip_first=False):
        order, _ = self.mro(cls, mod)
        for depth, (c, m) in enumerate(order):
            if skip_first and depth == 0:
                continue
            if name in c.methods:
                fn = c.methods[name]
                return Member(name, "property" if fn.is_property else "method", fn, c, m, depth)
            if name in c.attrs:
                return Member(name, "attr", c.attrs[name], c, m, depth)
            if name in c.classes:
                return Member(name, "class", c.classes[name], c, m, depth)
        return None

    # ------------------------------------------------- tipo de um membro
    def member_type(self, base, name, d=0) -> Optional[T]:
        if isinstance(base, ModT):
            t = self._module_symbol(base.mod, name, 0)
            if t is not None:
                return t
            sub = self.index.submodule(base.mod, name)
            return ModT(sub) if sub else None
        if isinstance(base, (Inst, Cls, SuperT)):
            is_inst = isinstance(base, Inst)
            skip = isinstance(base, SuperT)
            mem = self.find_member(base.cls, base.mod, name, skip_first=skip)
            if mem is None:
                _, ext = self.mro(base.cls, base.mod)
                for e in ext:
                    if hasattr(e, name):
                        attr = getattr(e, name)
                        return ExtT(attr, False) if (callable(attr) or inspect.ismodule(attr)) else None
                return None
            if mem.kind == "method":
                fn = mem.info
                bound = (is_inst or isinstance(base, SuperT)) and not fn.is_static or fn.is_classmethod
                return FuncT(fn, mem.owner_mod, mem.owner, base.cls, bound, base.mod)
            if mem.kind == "property":
                return self.return_type(FuncT(mem.info, mem.owner_mod, mem.owner, base.cls, True, base.mod))
            if mem.kind == "class":
                return Cls(mem.info, mem.owner_mod)
            if mem.kind == "enum":
                return Inst(base.cls, base.mod)
            return self.var_type(mem.info, mem.owner_mod, mem.owner)
        if isinstance(base, SeqT):
            if base.kind in ("list", "dict") and name in ("get", "pop", "setdefault", "popitem",
                                                         "values", "keys", "items", "copy"):
                return SeqMeth(base, name)
            return ExtT(getattr(_SEQ_BUILTIN.get(base.kind, list), name, None), False) \
                if hasattr(_SEQ_BUILTIN.get(base.kind, list), name) else None
        if isinstance(base, ExtT):
            try:
                attr = getattr(base.obj, name)
            except Exception:
                return None
            if inspect.ismodule(attr) or inspect.isclass(attr) or callable(attr):
                return ExtT(attr, False)
            if base.inst or inspect.ismodule(base.obj):
                return ExtT(type(attr), True)
            return None
        return None

    # ---------------------------------------------------- nomes de tipos
    def type_name(self, t, depth=0):
        if t is None or depth > 3:
            return ""
        if isinstance(t, Inst):
            return t.cls.name
        if isinstance(t, Cls):
            return f"type[{t.cls.name}]"
        if isinstance(t, ModT):
            return f"module {t.mod.rel_name}"
        if isinstance(t, SeqT):
            if t.kind == "dict":
                return f"dict[{self.type_name(t.key, depth + 1) or '?'}, {self.type_name(t.elem, depth + 1) or '?'}]"
            if t.kind == "tuple" and t.items is not None:
                return "tuple[" + ", ".join(self.type_name(i, depth + 1) or "?" for i in t.items) + "]"
            e = self.type_name(t.elem, depth + 1)
            return f"{t.kind}[{e}]" if e else t.kind
        if isinstance(t, ExtT):
            return getattr(t.obj, "__name__", "")
        if isinstance(t, FuncT):
            return "função"
        return ""


# ======================================================================
#  Geração de sugestões
# ======================================================================
def find_scope(mod: ModuleInfo, lineno: int):
    """(classe, função) mais internas que contêm a linha (1-based)."""
    cls = fn = None

    def visit(c):
        nonlocal cls, fn
        if c.line <= lineno <= max(c.end_line, c.line):
            cls = c
            for m in c.methods.values():
                if m.line <= lineno <= max(m.end_line, m.line):
                    fn = m
            for n in c.classes.values():
                visit(n)

    for c in mod.classes.values():
        visit(c)
    if cls is None or fn is None:
        for f in mod.functions.values():
            if f.line <= lineno <= max(f.end_line, f.line):
                fn = f
                cls = None
    return cls, fn


def _doc_loader_text(sig, body, origin):
    text = (body + "\n\n" if body else "") + origin
    return lambda: (sig, text[:1200])


def _ext_param(p):
    kinds = {inspect.Parameter.POSITIONAL_ONLY: "posonly", inspect.Parameter.POSITIONAL_OR_KEYWORD: "pos",
             inspect.Parameter.VAR_POSITIONAL: "var", inspect.Parameter.KEYWORD_ONLY: "kwonly",
             inspect.Parameter.VAR_KEYWORD: "kwvar"}
    ann = None
    if p.annotation is not inspect.Parameter.empty:
        ann = p.annotation if isinstance(p.annotation, str) else getattr(p.annotation, "__name__", str(p.annotation))
        ann = ann.replace("typing.", "")
    d = None if p.default is inspect.Parameter.empty else repr(p.default)
    return ParamInfo(p.name, ann, d, kinds.get(p.kind, "pos"))


class ProjectEngine:
    """Sugestões baseadas na estrutura indexada do projeto."""

    def __init__(self, index: Optional[ProjectIndex] = None):
        self.index = index
        self._live = {}

    @property
    def ready(self):
        return self.index is not None and self.index.stats.get("files", 0) > 0

    # ------------------------------------------------------- módulo do buffer
    def live_module(self, source, path):
        key = (path, hash(source))
        hit = self._live.get(key)
        if hit is not None:
            return hit
        if path:
            pkg, rel, member = self.index._names_for(path)
            p = os.path.abspath(path)
        else:
            pkg = rel = "<buffer>"
            p, member = "<buffer>.py", False
        mod = extract_module(source, p, pkg, rel, member)
        mod.live = True
        if len(self._live) > 6:
            self._live.clear()
        self._live[key] = mod
        return mod

    # ------------------------------------------------------------- membros
    def _member_item(self, R, mem):
        pr = 0 if mem.depth == 0 else 1
        owner = mem.owner.qualname if mem.owner else ""
        origin = f"{owner} — {R.rel(mem.owner_mod)}:{getattr(mem.info, 'line', 0)}"
        if mem.kind == "method":
            fn = mem.info
            drop = not fn.is_static
            return Completion(mem.name, "method", pr, detail=_short(fn.signature(drop), 46),
                              doc=_doc_loader_text(f"{fn.name}{fn.signature(drop)}", fn.doc, origin))
        if mem.kind == "property":
            fn = mem.info
            ret = fn.returns or R.type_name(R.return_type(FuncT(fn, mem.owner_mod, mem.owner, mem.owner, True)))
            return Completion(mem.name, "property", pr, detail=f": {ret}" if ret else "",
                              doc=_doc_loader_text(f"{fn.name}: {ret}" if ret else fn.name, fn.doc, origin))
        if mem.kind == "class":
            c = mem.info
            return Completion(mem.name, "class", pr, detail=_short(", ".join(c.bases)),
                              doc=_doc_loader_text(c.name, c.doc, origin))
        at = mem.info
        if mem.kind == "enum":
            ty = mem.owner.name
        else:
            ty = at.annotation or R.type_name(R.var_type(at, mem.owner_mod, mem.owner))
        kind = "constant" if (mem.kind == "enum" or (mem.name.isupper() and len(mem.name) > 1)) else "variable"
        return Completion(mem.name, kind, pr, detail=f": {_short(ty)}" if ty else "",
                          doc=_doc_loader_text(f"{mem.name}: {ty}" if ty else mem.name, at.doc, origin))

    def _ext_items(self, objs, instance, taken):
        out = []
        for o in objs:
            for name, c in members_of_object(o, instance).items():
                if name not in taken:
                    taken.add(name)
                    out.append(Completion(name, c.kind, 2, c.insert, c.doc, c.detail))
        return out

    def items_for_type(self, R, t, ctx):
        if isinstance(t, (Inst, Cls, SuperT)):
            members, ext = R.collect_members(t.cls, t.mod, not isinstance(t, Cls),
                                             skip_first=isinstance(t, SuperT))
            items = [self._member_item(R, m) for m in members.values()]
            items += self._ext_items(ext, not isinstance(t, Cls), set(members))
            if isinstance(t, Inst) and R.is_enum(t.cls, t.mod):
                for n, ty in (("name", "str"), ("value", "Any")):
                    items.append(Completion(n, "property", 1, detail=f": {ty}"))
            return items
        if isinstance(t, ModT):
            return self.module_items(R, t.mod)
        if isinstance(t, SeqT):
            return self._ext_items([_SEQ_BUILTIN.get(t.kind, list)], True, set())
        if isinstance(t, ExtT):
            if inspect.ismodule(t.obj):
                return list(members_of_object(t.obj).values())
            return self._ext_items([t.obj], t.inst, set())
        return []

    @staticmethod
    def _guess_kind(name, rec=None):
        if rec is not None and rec.kind == "import":
            return "module"
        if name.isupper() and len(name) > 1:
            return "constant"
        return "class" if name[:1].isupper() else "function"

    def module_items(self, R, mod, depth=0):
        items = []
        seen = set()
        names = mod.all_names

        def ok(n):
            return not n.startswith("_") and (names is None or n in names)

        for n, c in mod.classes.items():
            if ok(n):
                seen.add(n)
                items.append(Completion(n, "class", 0, detail=_short(", ".join(c.bases)),
                                        doc=_doc_loader_text(n, c.doc, f"{R.rel(mod)}:{c.line}")))
        for n, f in mod.functions.items():
            if ok(n):
                seen.add(n)
                items.append(Completion(n, "function", 0, detail=_short(f.signature(), 46),
                                        doc=_doc_loader_text(f"{n}{f.signature()}", f.doc, f"{R.rel(mod)}:{f.line}")))
        for n, v in mod.variables.items():
            if ok(n):
                seen.add(n)
                ty = v.annotation or ("" if mod.external else R.type_name(R.var_type(v, mod, None)))
                items.append(Completion(n, "constant" if n.isupper() and len(n) > 1 else "variable", 0,
                                        detail=f": {_short(ty)}" if ty else "",
                                        doc=_doc_loader_text(n, v.doc, f"{R.rel(mod)}:{v.line}")))
        for n in self.index.submodule_names(mod):
            if n not in seen:
                seen.add(n)
                items.append(Completion(n, "module", 1))
        if mod.is_package or mod.external:
            # nomes reexportados (`from .x import y`) — sem carregar os módulos de origem
            for n, rec in mod.imports.items():
                if n not in seen and ok(n):
                    seen.add(n)
                    items.append(Completion(n, self._guess_kind(n, rec), 1,
                                            detail=f"de {_short(rec.module or '.', 30)}"))
            for n in (names or []):
                if n not in seen:
                    seen.add(n)
                    items.append(Completion(n, self._guess_kind(n), 1))
            if depth < 2:
                for st in mod.star_imports[:8]:
                    src = self.index.find_module(st.module, st.level, mod)
                    if src is not None and src is not mod:
                        for it in self.module_items(R, src, depth + 1):
                            if it.name not in seen and not it.name.startswith("_"):
                                seen.add(it.name)
                                items.append(it)
        return items

    # ---------------------------------------------------- nomes no escopo
    def _scope_items(self, R, live, ctx, line):
        items = {}

        def add(c):
            if c.name not in items:
                items[c.name] = c

        fn = ctx.fn
        if fn is not None:
            for p in fn.params:
                t = R.resolve_name(p.name, ctx)
                ty = p.annotation or R.type_name(t)
                add(Completion(p.name, "param", 0, detail=f": {_short(ty)}" if ty else ""))
            for name, recs in fn.locals.items():
                if any(r.line <= line for r in recs):
                    ty = R.type_name(R.resolve_name(name, ctx))
                    add(Completion(name, "variable", 0, detail=f": {_short(ty)}" if ty else ""))
        for n, c in live.classes.items():
            add(Completion(n, "class", 1, detail=_short(", ".join(c.bases)),
                           doc=_doc_loader_text(n, c.doc, f"{R.rel(live)}:{c.line}")))
        for n, f in live.functions.items():
            add(Completion(n, "function", 1, detail=_short(f.signature(), 46),
                           doc=_doc_loader_text(f"{n}{f.signature()}", f.doc, f"{R.rel(live)}:{f.line}")))
        for n, v in live.variables.items():
            ty = v.annotation or R.type_name(R.var_type(v, live, None))
            add(Completion(n, "constant" if n.isupper() and len(n) > 1 else "variable", 1,
                           detail=f": {_short(ty)}" if ty else ""))
        imports = dict(live.imports)
        if fn is not None:
            imports.update(fn.local_imports)
        for n, rec in list(imports.items())[:150]:
            t = R.resolve_import(rec, live)
            if isinstance(t, Cls):
                add(Completion(n, "class", 1, detail=f"de {_short(rec.module or '.', 30)}",
                               doc=_doc_loader_text(t.cls.name, t.cls.doc, f"{R.rel(t.mod)}:{t.cls.line}")))
            elif isinstance(t, FuncT):
                add(Completion(n, "function", 1, detail=_short(t.fn.signature(), 46),
                               doc=_doc_loader_text(f"{t.fn.name}{t.fn.signature()}", t.fn.doc,
                                                    f"{R.rel(t.mod)}:{t.fn.line}")))
            elif isinstance(t, ModT):
                add(Completion(n, "module", 1, doc=_doc_loader_text(t.mod.name, t.mod.doc, R.rel(t.mod))))
        return list(items.values())

    # ------------------------------------------------------ chamadas/valores
    def callable_of(self, R, t) -> Optional[CallableInfo]:
        if isinstance(t, FuncT):
            fn = t.fn
            ps = fn.params[1:] if (t.bound and fn.params and not fn.is_static) else fn.params
            return CallableInfo(fn.name, ps, fn.doc, Ctx(t.mod, t.owner))
        if isinstance(t, Cls):
            mem = R.find_member(t.cls, t.mod, "__init__")
            if mem and mem.kind == "method":
                return CallableInfo(t.cls.name, mem.info.params[1:], t.cls.doc or mem.info.doc,
                                    Ctx(mem.owner_mod, mem.owner))
            order, ext = R.mro(t.cls, t.mod)
            is_dc = any(c.is_dataclass or any(b.split("[")[0].endswith("NamedTuple") for b in c.bases)
                        for c, _ in order)
            if is_dc:
                ps, seen = [], {}
                for c, m in reversed(order):
                    for name, at in c.attrs.items():
                        if at.class_level and at.annotation and not at.annotation.startswith("ClassVar"):
                            p = ParamInfo(name, at.annotation, "..." if at.values else None)
                            if name in seen:
                                ps[seen[name]] = p
                            else:
                                seen[name] = len(ps)
                                ps.append(p)
                ps.sort(key=lambda p: p.default is not None)     # sem default primeiro
                return CallableInfo(t.cls.name, ps, t.cls.doc, Ctx(t.mod, t.cls))
            for e in ext:
                try:
                    sig = inspect.signature(e)
                    return CallableInfo(t.cls.name, [_ext_param(p) for p in sig.parameters.values()],
                                        t.cls.doc, Ctx(t.mod, t.cls))
                except (TypeError, ValueError):
                    continue
            return CallableInfo(t.cls.name, [], t.cls.doc, Ctx(t.mod, t.cls))
        if isinstance(t, Inst):
            mem = R.find_member(t.cls, t.mod, "__call__")
            if mem and mem.kind == "method":
                return CallableInfo(t.cls.name, mem.info.params[1:], mem.info.doc, Ctx(mem.owner_mod, mem.owner))
        if isinstance(t, ExtT):
            try:
                sig = inspect.signature(t.obj)
            except (TypeError, ValueError):
                return None
            name = getattr(t.obj, "__name__", "")
            return CallableInfo(name, [_ext_param(p) for p in sig.parameters.values()],
                                first_doc(t.obj).split("\n\n")[0], Ctx(None))
        return None

    def _value_candidates(self, R, node, ctx, in_string, depth=0):
        """(texto, kind, detalhe) para o valor de um parâmetro com anotação."""
        out = []
        if node is None or depth > 4:
            return out
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return self._value_candidates(R, parse_expr(node.value), ctx, in_string, depth + 1)
            return out
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return (self._value_candidates(R, node.left, ctx, in_string, depth + 1) +
                    self._value_candidates(R, node.right, ctx, in_string, depth + 1))
        if isinstance(node, ast.Subscript):
            h = _head(node.value)
            sl = node.slice
            elts = sl.elts if isinstance(sl, ast.Tuple) else [sl]
            if h == "Literal":
                for e in elts:
                    if isinstance(e, ast.Constant):
                        v = e.value
                        if isinstance(v, str):
                            out.append((v if in_string else '"' + v.replace('"', '\\"') + '"', "constant", "literal"))
                        else:
                            out.append((repr(v), "constant", "literal"))
            elif h in ("Optional", "Union"):
                for e in elts:
                    if not (isinstance(e, ast.Constant) and e.value is None):
                        out += self._value_candidates(R, e, ctx, in_string, depth + 1)
            return out
        if isinstance(node, (ast.Name, ast.Attribute)):
            if _head(node) == "bool":
                return [("True", "keyword", "bool"), ("False", "keyword", "bool")]
            t = R.infer(node, Ctx(ctx.mod, ctx.cls))
            text = ast.unparse(node)
            if isinstance(t, Cls) and R.is_enum(t.cls, t.mod):
                members, _ = R.collect_members(t.cls, t.mod, False)
                for n, m in members.items():
                    if m.kind == "enum":
                        out.append((f"{text}.{n}", "constant", t.cls.name))
            elif isinstance(t, ExtT) and inspect.isclass(t.obj):
                import enum
                if issubclass(t.obj, enum.Enum):
                    for m in t.obj:
                        out.append((f"{text}.{m.name}", "constant", t.obj.__name__))
        return out

    def _call_items(self, R, call, ctx):
        if call is None:
            return []
        node = parse_expr(call.callee)
        ci = self.callable_of(R, R.infer(node, ctx))
        if not ci:
            return []
        items = []
        params = ci.params
        simple = re.fullmatch(r"[\w.\"']*", call.arg_text or "") is not None
        if not simple:
            return []
        if not call.kw and not call.in_string:
            for i, p in enumerate(params):
                if p.kind in ("var", "kwvar", "posonly") or p.name in call.used_kwargs:
                    continue
                if p.kind == "pos" and i < call.index:
                    continue
                items.append(Completion(p.name + "=", "param", -1,
                                        detail=f": {_short(p.annotation)}" if p.annotation else "",
                                        doc=_doc_loader_text(p.render(), "", f"parâmetro de {ci.name}()")))
        active = None
        if call.kw:
            active = next((p for p in params if p.name == call.kw), None)
        elif call.index < len(params) and params[call.index].kind not in ("var", "kwvar"):
            active = params[call.index]
        if active is not None and active.annotation:
            for text, kind, det in self._value_candidates(R, parse_expr(active.annotation), ci.ctx or ctx,
                                                          call.in_string):
                items.append(Completion(text, kind, -2, detail=det))
        return items

    # ------------------------------------------------------- auto-import
    def _auto_import_items(self, R, live, ctx, prefix, path):
        if len(prefix) < 2:
            return []
        visible = set(live.classes) | set(live.functions) | set(live.variables) | set(live.imports)
        if ctx.fn is not None:
            visible |= set(ctx.fn.local_imports) | set(ctx.fn.locals) | {p.name for p in ctx.fn.params}
        items = []
        for name, kind, mod in self.index.symbol_candidates(prefix, 80):
            if name in visible or os.path.normcase(mod.path) == os.path.normcase(live.path):
                continue
            imp = self.index.import_name_for(mod, path)
            obj = mod.classes.get(name) or mod.functions.get(name)
            sig = ""
            doc = ""
            if kind == "function":
                sig, doc = f"{name}{obj.signature()}", obj.doc
            else:
                doc = obj.doc
                sig = name
            items.append(Completion(name, kind, 3, detail=f"importar de {_short(imp, 28)}",
                                    auto_import=(imp, name),
                                    doc=_doc_loader_text(sig, doc, f"{R.rel(mod)}:{obj.line}")))
            if len(items) >= 25:
                break
        return items

    # ------------------------------------------------------------ imports
    def _module_name_items(self, parent, from_path=None):
        pref = parent + "." if parent else ""
        names = set()
        here = os.path.normcase(os.path.dirname(os.path.abspath(from_path))) if from_path else None
        for m in self.index.modules.values():
            names.add(m.name if m.is_package_member else m.rel_name)
            if here and os.path.normcase(os.path.dirname(m.path)) == here and not m.is_package:
                names.add(os.path.splitext(os.path.basename(m.path))[0])
        seen, out = set(), []
        for n in sorted(names):
            if n.startswith(pref):
                seg = n[len(pref):].split(".")[0]
                if seg and not seg.startswith("_") and seg not in seen:
                    seen.add(seg)
                    out.append(Completion(seg, "module", 1))
        ext = self.index.external
        if ext is not None:                 # pacotes instalados no venv
            if not parent:
                for n in ext.names():
                    if n not in seen:
                        seen.add(n)
                        out.append(Completion(n, "module", 2, detail="venv"))
            elif parent.split(".")[0] in ext.catalog:
                pm = ext.find(parent)
                if pm is not None:
                    for n in ext.list_submodules(pm):
                        if n not in seen:
                            seen.add(n)
                            out.append(Completion(n, "module", 2, detail="venv"))
        return out

    def _import_names_items(self, R, modname, live):
        src = self.index.find_module(modname, 0, live)
        if src is None:
            return []
        items = self.module_items(R, src)
        have = {i.name for i in items}
        for n, rec in src.imports.items():     # reexports (ex.: __init__.py)
            if n not in have and not n.startswith("_"):
                t = R.resolve_import(rec, src)
                if isinstance(t, (Cls, FuncT, ModT)):
                    k = "class" if isinstance(t, Cls) else "function" if isinstance(t, FuncT) else "module"
                    items.append(Completion(n, k, 1, detail=f"de {_short(rec.module or '.', 30)}"))
        return items

    # --------------------------------------------------------------- entrada
    def complete(self, source, line, col, path=None):
        if not self.ready:
            return []
        R = Resolver(self.index)
        lines = source.split("\n")
        cur = lines[line] if line < len(lines) else ""
        before = cur[:col]
        m = re.match(r"\s*from\s+([\w.]*)$", before)
        if m:
            parent = m.group(1).rsplit(".", 1)[0] if "." in m.group(1) else ""
            return self._module_name_items(parent, path)
        m = re.match(r"\s*from\s+([\w.]+)\s+import\s+(?:[\w\s,]*,\s*)?\w*$", before)
        if m:
            live = self.live_module(source, path)
            return self._import_names_items(R, m.group(1), live)
        m = re.match(r"\s*import\s+(?:[\w.\s,]*,\s*)?([\w.]*)$", before)
        if m:
            parent = m.group(1).rsplit(".", 1)[0] if "." in m.group(1) else ""
            return self._module_name_items(parent, path)

        live = self.live_module(source, path)
        cls, fn = find_scope(live, line + 1)
        ctx = Ctx(live, cls, fn, line + 1)
        m = re.search(r"\.(\w*)$", before)
        if m:
            expr = extract_expr(before[:m.start()])
            node = parse_expr(expr) if expr else None
            if node is None:
                return []
            return self.items_for_type(R, R.infer(node, ctx), ctx)

        prefix = re.search(r"(\w*)$", before).group(1)
        items = self._scope_items(R, live, ctx, line + 1)
        call = analyze_call("\n".join(lines[:line] + [before]))
        items += self._call_items(R, call, ctx)
        if call is None or not call.in_string:
            items += self._auto_import_items(R, live, ctx, prefix, path)
        return items

    def signature(self, source, line, col, path=None) -> Optional[SignatureInfo]:
        if not self.ready:
            return None
        lines = source.split("\n")
        text = "\n".join(lines[:line] + [lines[line][:col] if line < len(lines) else ""])
        call = analyze_call(text)
        if call is None:
            return None
        R = Resolver(self.index)
        live = self.live_module(source, path)
        cls, fn = find_scope(live, line + 1)
        node = parse_expr(call.callee)
        if node is None:
            return None
        ci = self.callable_of(R, R.infer(node, Ctx(live, cls, fn, line + 1)))
        if ci is None:
            return None
        params = ci.params
        labels = [p.render() for p in params]
        if call.kw:
            idx = next((i for i, p in enumerate(params) if p.name == call.kw), None)
            if idx is None:
                idx = next((i for i, p in enumerate(params) if p.kind == "kwvar"), 0)
        else:
            idx = call.index
            if idx >= len(params):
                idx = next((i for i, p in enumerate(params) if p.kind == "var"), max(0, len(params) - 1))
            elif params[idx].kind == "kwonly":
                idx = next((i for i, p in enumerate(params) if p.kind == "var"), idx)
        doc = " ".join((ci.doc or "").strip().splitlines()[:2])[:160]
        return SignatureInfo(f"{ci.name}({', '.join(labels)})", labels, idx, doc)
