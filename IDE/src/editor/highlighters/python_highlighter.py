from PySide6.QtGui import QTextCharFormat, QColor, QFont
from PySide6.QtCore import QRegularExpression
from .base_highlighter import BaseHighlighter

class PythonHighlighter(BaseHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.setup_rules()
        
    def setup_rules(self):
        self.setup_common_rules()
        
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#569CD6"))
        keyword_format.setFontWeight(QFont.Weight.Bold)
        
        python_keywords = [
            "and", "as", "assert", "async", "await", "break", "class", 
            "continue", "def", "del", "elif", "else", "except", "finally", 
            "for", "from", "global", "if", "import", "in", "is", "lambda", 
            "nonlocal", "not", "or", "pass", "raise", "return", "try", 
            "while", "with", "yield", "True", "False", "None"
        ]
        
        for keyword in python_keywords:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{keyword}\\b"), keyword_format)
            )
        
        function_format = QTextCharFormat()
        function_format.setForeground(QColor("#DCDCAA"))
        
        builtin_functions = [
            "abs", "all", "any", "bin", "bool", "chr", "dict", "dir", 
            "enumerate", "eval", "filter", "float", "format", "hash", 
            "help", "int", "len", "list", "map", "max", "min", "next", 
            "open", "ord", "pow", "print", "range", "repr", "reversed", 
            "round", "set", "sorted", "str", "sum", "tuple", "type", "zip"
        ]
        
        for function in builtin_functions:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{function}\\b"), function_format)
            )
        
        self.multi_line_comment_format = QTextCharFormat()
        self.multi_line_comment_format.setForeground(QColor("#6A9955"))
        
        self.comment_start = QRegularExpression(r'"""')
        self.comment_end = QRegularExpression(r'"""')
        
        single_line_comment_format = QTextCharFormat()
        single_line_comment_format.setForeground(QColor("#6A9955"))
        self.highlighting_rules.append((QRegularExpression(r"#[^\n]*"), single_line_comment_format))
        
        decorator_format = QTextCharFormat()
        decorator_format.setForeground(QColor("#CE9178"))
        self.highlighting_rules.append((QRegularExpression(r"@\w+"), decorator_format))
    
    def highlightBlock(self, text):
        super().highlightBlock(text)
        self.setCurrentBlockState(0)
        
        start_index = 0
        if self.previousBlockState() != 1:
            start_index = self.comment_start.match(text).capturedStart()
        
        while start_index >= 0:
            end_match = self.comment_end.match(text, start_index)
            end_index = end_match.capturedStart()
            comment_length = 0
            
            if end_index == -1:
                self.setCurrentBlockState(1)
                comment_length = len(text) - start_index
            else:
                comment_length = end_index - start_index + end_match.capturedLength()
            
            self.setFormat(start_index, comment_length, self.multi_line_comment_format)
            start_index = self.comment_start.match(text, start_index + comment_length).capturedStart()