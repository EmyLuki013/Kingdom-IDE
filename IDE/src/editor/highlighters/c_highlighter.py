from PySide6.QtGui import QTextCharFormat, QColor, QFont
from PySide6.QtCore import QRegularExpression
from .base_highlighter import BaseHighlighter

class CHighlighter(BaseHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.setup_rules()
        
    def setup_rules(self):
        self.setup_common_rules()
        
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#569CD6"))
        keyword_format.setFontWeight(QFont.Weight.Bold)
        
        c_keywords = [
            "auto", "break", "case", "char", "const", "continue", "default", 
            "do", "double", "else", "enum", "extern", "float", "for", "goto", 
            "if", "int", "long", "register", "return", "short", "signed", 
            "sizeof", "static", "struct", "switch", "typedef", "union", 
            "unsigned", "void", "volatile", "while"
        ]
        
        for keyword in c_keywords:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{keyword}\\b"), keyword_format)
            )
        
        type_format = QTextCharFormat()
        type_format.setForeground(QColor("#4EC9B0"))
        
        types = ["void", "int", "float", "double", "char", "bool"]
        for type_name in types:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{type_name}\\b"), type_format)
            )
        
        preprocessor_format = QTextCharFormat()
        preprocessor_format.setForeground(QColor("#C586C0"))
        self.highlighting_rules.append((QRegularExpression(r"#\w+"), preprocessor_format))
        
        self.multi_line_comment_format = QTextCharFormat()
        self.multi_line_comment_format.setForeground(QColor("#6A9955"))
        
        self.comment_start = QRegularExpression(r"/\*")
        self.comment_end = QRegularExpression(r"\*/")