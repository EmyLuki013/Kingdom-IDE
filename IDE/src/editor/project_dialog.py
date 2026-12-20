"""Janela para explorar a estrutura indexada do projeto."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLineEdit, QTreeWidget, QTreeWidgetItem, QLabel)

MAX_ITEMS = 30000


class ProjectIndexDialog(QDialog):
    open_requested = Signal(str, int)      # caminho, linha

    def __init__(self, index, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Estrutura indexada do projeto")
        self.resize(900, 620)
        lay = QVBoxLayout(self)
        self.info = QLabel(index.describe() if index else "Nenhum projeto indexado.")
        lay.addWidget(self.info)
        self.filter = QLineEdit(placeholderText="Filtrar por nome (classe, método, atributo, módulo)…")
        lay.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Nome", "Tipo", "Detalhe"])
        self.tree.setColumnWidth(0, 360)
        self.tree.setColumnWidth(1, 110)
        lay.addWidget(self.tree)
        self.filter.textChanged.connect(self._apply_filter)
        self.tree.itemDoubleClicked.connect(self._open)
        self._count = 0
        if index:
            self._fill(index)

    def _add(self, parent, name, kind, detail, path, line):
        self._count += 1
        if self._count > MAX_ITEMS:
            return None
        it = QTreeWidgetItem(parent, [name, kind, detail])
        it.setData(0, Qt.ItemDataRole.UserRole, (path, line))
        return it

    def _fill(self, index):
        for m in sorted(index.modules.values(), key=lambda m: m.rel_name):
            mi = self._add(self.tree, m.rel_name + (" (parcial)" if m.partial else ""),
                           "módulo", m.doc.split("\n")[0][:80], m.path, 1)
            if mi is None:
                break
            for c in m.classes.values():
                self._add_class(mi, c, m)
            for f in m.functions.values():
                self._add(mi, f.name, "função", f.signature(), m.path, f.line)
            for v in m.variables.values():
                self._add(mi, v.name, "variável", v.annotation or "", m.path, v.line)
        ext = getattr(index, "external", None)
        if ext is not None:
            mods = list(ext.mods.values())
            root = QTreeWidgetItem(self.tree, [f"[venv] {len(mods)} módulos carregados "
                                               f"de {ext.stats['packages']} pacotes", "venv",
                                               "carregados sob demanda"])
            for m in sorted(mods, key=lambda m: m.name):
                mi = self._add(root, m.name, "módulo", "", m.path, 1)
                if mi is None:
                    break
                for c in m.classes.values():
                    self._add_class(mi, c, m)
                for f in m.functions.values():
                    self._add(mi, f.name, "função", f.signature(), m.path, f.line)

    def _add_class(self, parent, c, m):
        ci = self._add(parent, c.name, "classe", ", ".join(c.bases), m.path, c.line)
        if ci is None:
            return
        for f in c.methods.values():
            kind = "propriedade" if f.is_property else "método"
            self._add(ci, f.name, kind, f.signature(), m.path, f.line)
        for a in c.attrs.values():
            self._add(ci, a.name, "atributo" if not a.class_level else "var. de classe",
                      a.annotation or (a.values[0].expr[:40] if a.values else ""), m.path, a.line)
        for n in c.classes.values():
            self._add_class(ci, n, m)

    def _apply_filter(self, text):
        t = text.strip().lower()

        def visit(item):
            own = not t or t in item.text(0).lower()
            child_vis = False
            for i in range(item.childCount()):
                child_vis |= visit(item.child(i))
            show = own or child_vis
            item.setHidden(not show)
            if t and child_vis:
                item.setExpanded(True)
            return show
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))

    def _open(self, item, _col):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data[0]:
            self.open_requested.emit(data[0], data[1])
