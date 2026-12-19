"""Cores do editor (paleta baseada no VSCode Dark+ / Light+)."""
import re
from dataclasses import dataclass, field
from PySide6.QtGui import QColor

DARK_TOKENS = dict(
    comment="#6A9955", string="#CE9178", escape="#D7BA7D", number="#B5CEA8",
    kw_flow="#C586C0", kw="#569CD6", const="#569CD6",
    func="#DCDCAA", cls="#4EC9B0", var="#9CDCFE", constvar="#4FC1FF",
    mod="#4EC9B0", attr="#9CDCFE", decorator="#DCDCAA", fbrace="#569CD6",
    selfcls="#569CD6", fop="#D4D4D4",
)
LIGHT_TOKENS = dict(
    comment="#008000", string="#A31515", escape="#EE0000", number="#098658",
    kw_flow="#AF00DB", kw="#0000FF", const="#0000FF",
    func="#795E26", cls="#267F99", var="#001080", constvar="#0070C1",
    mod="#267F99", attr="#001080", decorator="#795E26", fbrace="#0000FF",
    selfcls="#0000FF", fop="#000000",
)


@dataclass
class EditorColors:
    is_dark: bool = True
    bg: QColor = field(default_factory=lambda: QColor("#1E1E1E"))
    fg: QColor = field(default_factory=lambda: QColor("#D4D4D4"))
    gutter_fg: QColor = field(default_factory=lambda: QColor("#858585"))
    gutter_active: QColor = field(default_factory=lambda: QColor("#C6C6C6"))
    current_line: QColor = field(default_factory=lambda: QColor("#2A2D2E"))
    bracket: QColor = field(default_factory=lambda: QColor(255, 255, 255, 50))
    search: QColor = field(default_factory=lambda: QColor("#623315"))
    search_current: QColor = field(default_factory=lambda: QColor("#515C6A"))
    guide: QColor = field(default_factory=lambda: QColor("#404040"))
    error: QColor = field(default_factory=lambda: QColor("#F14C4C"))
    popup_bg: QColor = field(default_factory=lambda: QColor("#252526"))
    popup_border: QColor = field(default_factory=lambda: QColor("#454545"))
    popup_fg: QColor = field(default_factory=lambda: QColor("#CCCCCC"))
    popup_dim: QColor = field(default_factory=lambda: QColor("#8C8C8C"))
    popup_sel: QColor = field(default_factory=lambda: QColor("#04395E"))
    tokens: dict = field(default_factory=lambda: dict(DARK_TOKENS))


def build_colors(bg="#1E1E1E", fg=None) -> EditorColors:
    bgc = QColor(bg)
    if not bgc.isValid():
        bgc = QColor("#1E1E1E")
    dark = bgc.lightness() < 128
    c = EditorColors(is_dark=dark, bg=bgc)
    if dark:
        c.fg = QColor(fg) if fg and QColor(fg).isValid() else QColor("#D4D4D4")
        c.current_line = bgc.lighter(118)
        c.guide = bgc.lighter(190)
        c.tokens = dict(DARK_TOKENS)
        c.tokens["fop"] = c.fg.name()
    else:
        c.fg = QColor(fg) if fg and QColor(fg).isValid() else QColor("#000000")
        c.gutter_fg = QColor("#237893")
        c.gutter_active = QColor("#0B216F")
        c.current_line = bgc.darker(105)
        c.bracket = QColor(0, 0, 0, 40)
        c.search = QColor("#F8C9AB")
        c.search_current = QColor("#A8AC94")
        c.guide = QColor("#D3D3D3")
        c.error = QColor("#E51400")
        c.popup_bg = QColor("#F3F3F3")
        c.popup_border = QColor("#C8C8C8")
        c.popup_fg = QColor("#333333")
        c.popup_dim = QColor("#777777")
        c.popup_sel = QColor("#D6EBFF")
        c.tokens = dict(LIGHT_TOKENS)
        c.tokens["fop"] = c.fg.name()
    return c


def colors_from_stylesheet(css: str) -> EditorColors:
    """Lê background/color do último bloco QPlainTextEdit do CSS do tema."""
    bg = fg = None
    for m in re.finditer(r"QPlainTextEdit\s*\{([^}]*)\}", css or ""):
        body = m.group(1)
        b = re.search(r"(?<![-\w])background-color\s*:\s*(#[0-9A-Fa-f]{3,8})", body)
        f = re.search(r"(?<![-\w])color\s*:\s*(#[0-9A-Fa-f]{3,8})", body)
        bg = b.group(1) if b else bg
        fg = f.group(1) if f else fg
    return build_colors(bg or "#1E1E1E", fg)
