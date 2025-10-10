from PySide6.QtGui import QTextCharFormat, QColor, QFont
from PySide6.QtCore import QRegularExpression
from .base_highlighter import BaseHighlighter

class JavaHighlighter(BaseHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.setup_rules()
        
    def setup_rules(self):
        self.setup_common_rules()
        
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#569CD6"))
        keyword_format.setFontWeight(QFont.Weight.Bold)
        
        java_keywords = [
            "abstract", "assert", "boolean", "break", "byte", "case", "catch", 
            "char", "class", "const", "continue", "default", "do", "double", 
            "else", "enum", "extends", "final", "finally", "float", "for", 
            "goto", "if", "implements", "import", "instanceof", "int", 
            "interface", "long", "native", "new", "package", "private", 
            "protected", "public", "return", "short", "static", "strictfp", 
            "super", "switch", "synchronized", "this", "throw", "throws", 
            "transient", "try", "void", "volatile", "while", "true", "false", "null"
        ]
        
        for keyword in java_keywords:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{keyword}\\b"), keyword_format)
            )
        
        self.multi_line_comment_format = QTextCharFormat()
        self.multi_line_comment_format.setForeground(QColor("#6A9955"))
        
        self.comment_start = QRegularExpression(r"/\*")
        self.comment_end = QRegularExpression(r"\*/")