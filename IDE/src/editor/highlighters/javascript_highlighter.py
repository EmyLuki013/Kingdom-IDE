from PySide6.QtGui import QTextCharFormat, QColor, QFont
from PySide6.QtCore import QRegularExpression
from .base_highlighter import BaseHighlighter

class JavaScriptHighlighter(BaseHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.setup_rules()
        
    def setup_rules(self):
        self.setup_common_rules()
        
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#569CD6"))
        keyword_format.setFontWeight(QFont.Weight.Bold)
        
        js_keywords = [
            "break", "case", "catch", "class", "const", "continue", "debugger", 
            "default", "delete", "do", "else", "export", "extends", "finally", 
            "for", "function", "if", "import", "in", "instanceof", "new", 
            "return", "super", "switch", "this", "throw", "try", "typeof", 
            "var", "void", "while", "with", "yield", "let", "await", "async",
            "true", "false", "null", "undefined", "NaN", "Infinity"
        ]
        
        for keyword in js_keywords:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{keyword}\\b"), keyword_format)
            )
        
        function_format = QTextCharFormat()
        function_format.setForeground(QColor("#DCDCAA"))
        
        builtin_functions = [
            "console", "alert", "prompt", "confirm", "setTimeout", "setInterval", 
            "parseInt", "parseFloat", "isNaN", "isFinite", "eval", "encodeURI", 
            "decodeURI", "Object", "Array", "String", "Number", "Boolean", 
            "Date", "Math", "RegExp", "Error", "JSON", "Promise", "Map", "Set"
        ]
        
        for function in builtin_functions:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{function}\\b"), function_format)
            )
        
        self.multi_line_comment_format = QTextCharFormat()
        self.multi_line_comment_format.setForeground(QColor("#6A9955"))
        
        self.comment_start = QRegularExpression(r"/\*")
        self.comment_end = QRegularExpression(r"\*/")