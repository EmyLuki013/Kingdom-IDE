"""Popup de autocomplete (estilo VSCode) e dica de assinatura de funções."""
import html

from PySide6.QtCore import Qt, QSize, QRect, QPoint, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QGuiApplication
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QStyledItemDelegate, QStyle, QSizePolicy)

from .editor_theme import build_colors

# tipo -> (letra, cor do ícone, rótulo)
KIND_STYLE = {
    "class":    ("C", "#EE9D28", "classe"),
    "function": ("ƒ", "#B180D7", "função"),
    "method":   ("ƒ", "#B180D7", "método"),
    "variable": ("x", "#75BEFF", "variável"),
    "constant": ("π", "#75BEFF", "constante"),
    "module":   ("M", "#9CDCFE", "módulo"),
    "keyword":  ("k", "#A0A0A0", "palavra-chave"),
    "property": ("p", "#75BEFF", "propriedade"),
    "param":    ("a", "#75BEFF", "parâmetro"),
    "snippet":  ("s", "#A0A0A0", "snippet"),
    "text":     ("t", "#A0A0A0", "texto"),
}
ITEM_H = 22
ROLE = Qt.ItemDataRole.UserRole + 1


class _Delegate(QStyledItemDelegate):
    def __init__(self, popup):
        super().__init__(popup)
        self.popup = popup

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ITEM_H)

    def paint(self, p: QPainter, option, index):
        c = self.popup.colors
        comp = index.data(ROLE)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            p.fillRect(r, c.popup_sel)
        letter, color, label = KIND_STYLE.get(comp.kind, KIND_STYLE["variable"])
        box = QRect(r.x() + 6, r.y() + 3, 16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        col = QColor(color)
        col.setAlpha(55)
        p.setBrush(col)
        p.drawRoundedRect(box, 3, 3)
        f = QFont(option.font)
        f.setBold(True)
        f.setPointSizeF(max(7.0, option.font.pointSizeF() - 2))
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, letter)
        p.setFont(option.font)
        p.setPen(QColor("#FFFFFF") if selected and c.is_dark else c.popup_fg)
        fm = p.fontMetrics()
        name_w = fm.horizontalAdvance(comp.name)
        name_rect = QRect(r.x() + 28, r.y(), min(name_w + 4, r.width() - 130), r.height())
        p.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, comp.name)
        if comp.detail:
            x0 = r.x() + 28 + name_w + 10
            avail = r.right() - 110 - x0
            if avail > 30:
                p.setPen(c.popup_dim)
                txt = fm.elidedText(comp.detail, Qt.TextElideMode.ElideRight, avail)
                p.drawText(QRect(x0, r.y(), avail, r.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
                p.setPen(QColor("#FFFFFF") if selected and c.is_dark else c.popup_fg)
        p.setPen(c.popup_dim)
        kr = QRect(r.right() - 104, r.y(), 98, r.height())
        p.drawText(kr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, label)
        p.restore()


class _TipWindow(QFrame):
    """Janela flutuante que nunca rouba o foco do editor."""
    def __init__(self, editor):
        super().__init__(editor.window())
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.editor = editor


class CodeSuggestionPopup(_TipWindow):
    accepted = Signal(object)

    def __init__(self, editor):
        super().__init__(editor)
        self.colors = build_colors()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setItemDelegate(_Delegate(self))
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setFixedWidth(380)
        self.list.itemClicked.connect(lambda it: self.accepted.emit(it.data(ROLE)))
        self.list.currentRowChanged.connect(self._schedule_doc)
        lay.addWidget(self.list)
        self.doc = QLabel()
        self.doc.setWordWrap(True)
        self.doc.setTextFormat(Qt.TextFormat.RichText)
        self.doc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.doc.setFixedWidth(320)
        self.doc.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        self.doc.setContentsMargins(8, 6, 8, 6)
        self.doc.hide()
        lay.addWidget(self.doc)
        self._doc_timer = QTimer(self)
        self._doc_timer.setSingleShot(True)
        self._doc_timer.setInterval(120)
        self._doc_timer.timeout.connect(self._load_doc)
        self.set_colors(self.colors)

    def set_colors(self, colors):
        self.colors = colors
        self.setStyleSheet(
            f"CodeSuggestionPopup {{ background:{colors.popup_bg.name()};"
            f" border:1px solid {colors.popup_border.name()}; }}"
            f"QListWidget {{ background:{colors.popup_bg.name()}; border:none; outline:0; }}"
            f"QLabel {{ background:{colors.popup_bg.name()}; color:{colors.popup_fg.name()};"
            f" border-left:1px solid {colors.popup_border.name()}; }}")

    # ---------------------------------------------------------------- API
    def show_items(self, items, anchor_top_left: QPoint, line_height: int):
        self.set_items(items)
        rows = min(self.list.count(), 10)
        h = rows * ITEM_H + 4
        self.list.setFixedHeight(h)
        self.doc.setFixedHeight(h)
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor_top_left) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        x = min(anchor_top_left.x(), avail.right() - self.width())
        y = anchor_top_left.y() + line_height + 2
        if y + self.height() > avail.bottom():
            y = anchor_top_left.y() - self.height() - 2
        self.move(max(avail.left(), x), max(avail.top(), y))
        if not self.isVisible():
            self.show()
        self.raise_()

    def set_items(self, items):
        self.list.blockSignals(True)
        self.list.clear()
        for comp in items:
            it = QListWidgetItem(comp.name)
            it.setData(ROLE, comp)
            it.setSizeHint(QSize(0, ITEM_H))
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.list.setCurrentRow(0)
        rows = min(self.list.count(), 10)
        self.list.setFixedHeight(rows * ITEM_H + 4)
        self.doc.setFixedHeight(rows * ITEM_H + 4)
        self._schedule_doc()

    def move_selection(self, delta):
        n = self.list.count()
        if n:
            self.list.setCurrentRow(max(0, min(n - 1, self.list.currentRow() + delta)))

    def current_completion(self):
        it = self.list.currentItem()
        return it.data(ROLE) if it else None

    def hideEvent(self, e):
        self._doc_timer.stop()
        super().hideEvent(e)

    # --------------------------------------------------------------- docs
    def _schedule_doc(self, *_):
        self._doc_timer.start()

    def _load_doc(self):
        comp = self.current_completion()
        if not comp or not comp.doc:
            self.doc.hide()
            self.adjustSize()
            return
        try:
            sig, text = comp.doc()
        except Exception:
            sig, text = "", ""
        if not sig and not text:
            self.doc.hide()
            self.adjustSize()
            return
        parts = []
        if sig:
            parts.append(f"<div style='font-family:Consolas,monospace;font-weight:bold'>"
                         f"{html.escape(sig)}</div>")
        if text:
            parts.append("<div style='white-space:pre-wrap'>" +
                         html.escape("\n".join(text.splitlines()[:14])) + "</div>")
        self.doc.setText("<br>".join(parts))
        h = max(self.list.height(), 6 * ITEM_H + 4)
        self.list.setFixedHeight(h)
        self.doc.setFixedHeight(h)
        self.doc.show()
        self.adjustSize()


class SignatureTip(_TipWindow):
    def __init__(self, editor):
        super().__init__(editor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.label)
        self.set_colors(build_colors())

    def set_colors(self, colors):
        self.colors = colors
        self.setStyleSheet(
            f"SignatureTip {{ background:{colors.popup_bg.name()};"
            f" border:1px solid {colors.popup_border.name()}; }}"
            f"QLabel {{ color:{colors.popup_fg.name()}; font-family:Consolas,monospace; }}")

    def show_signature(self, info, top_left: QPoint, line_height: int):
        parts = []
        for i, p in enumerate(info.params):
            esc = html.escape(p)
            parts.append(f"<b style='color:{self.colors.tokens['kw']}'>{esc}</b>"
                         if i == info.index or (info.index >= len(info.params) and
                                                i == len(info.params) - 1 and p.startswith("*"))
                         else esc)
        name = html.escape(info.label.split("(", 1)[0])
        text = f"{name}({', '.join(parts)})"
        if getattr(info, "doc", ""):
            text += (f"<br><span style='color:{self.colors.popup_dim.name()};font-family:sans-serif'>"
                     f"{html.escape(info.doc)}</span>")
        self.label.setText(text)
        self.adjustSize()
        screen = QGuiApplication.screenAt(top_left) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        x = min(top_left.x(), avail.right() - self.width())
        y = top_left.y() - self.height() - 4
        if y < avail.top():
            y = top_left.y() + line_height + 4
        self.move(max(avail.left(), x), y)
        if not self.isVisible():
            self.show()
