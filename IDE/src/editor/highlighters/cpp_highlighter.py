from PySide6.QtGui import QTextCharFormat, QColor, QFont
from PySide6.QtCore import QRegularExpression
from .base_highlighter import BaseHighlighter

class CppHighlighter(BaseHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.setup_rules()
        
    def setup_rules(self):
        self.setup_common_rules()
        
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#569CD6"))
        keyword_format.setFontWeight(QFont.Weight.Bold)
        
        cpp_keywords = [
            "alignas", "alignof", "and", "and_eq", "asm", "atomic_cancel", 
            "atomic_commit", "atomic_noexcept", "auto", "bitand", "bitor", 
            "bool", "break", "case", "catch", "char", "char8_t", "char16_t", 
            "char32_t", "class", "compl", "concept", "const", "consteval", 
            "constexpr", "const_cast", "continue", "co_await", "co_return", 
            "co_yield", "decltype", "default", "delete", "do", "double", 
            "dynamic_cast", "else", "enum", "explicit", "export", "extern", 
            "false", "float", "for", "friend", "goto", "if", "inline", "int", 
            "long", "mutable", "namespace", "new", "noexcept", "not", "not_eq", 
            "nullptr", "operator", "or", "or_eq", "private", "protected", 
            "public", "reflexpr", "register", "reinterpret_cast", "requires", 
            "return", "short", "signed", "sizeof", "static", "static_assert", 
            "static_cast", "struct", "switch", "synchronized", "template", 
            "this", "thread_local", "throw", "true", "try", "typedef", 
            "typeid", "typename", "union", "unsigned", "using", "virtual", 
            "void", "volatile", "wchar_t", "while", "xor", "xor_eq"
        ]
        
        for keyword in cpp_keywords:
            self.highlighting_rules.append(
                (QRegularExpression(f"\\b{keyword}\\b"), keyword_format)
            )
        
        type_format = QTextCharFormat()
        type_format.setForeground(QColor("#4EC9B0"))
        
        types = ["void", "int", "float", "double", "char", "bool", "string"]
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