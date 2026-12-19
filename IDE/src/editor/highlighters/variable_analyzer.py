# variable_analyzer.py
from PySide6.QtGui import QTextCharFormat, QColor
from PySide6.QtCore import QRegularExpression
import ast
import re

class VariableAnalyzer:
    def __init__(self):
        self.variables = {}  # nome_da_variavel -> QTextCharFormat
        self.colors = [
            "#4EC9B0", "#9CDCFE", "#CE9178", "#B5CEA8", 
            "#C586C0", "#DCDCAA", "#6A9955", "#569CD6"
        ]
        self.color_index = 0
        
        # Palavras que NUNCA devem ser coloridas como variáveis (keywords + builtins)
        self.exceptions = {
            'and', 'or', 'not', 'if', 'elif', 'else', 'for', 'while', 'break',
            'continue', 'return', 'def', 'class', 'import', 'from', 'as', 'with',
            'try', 'except', 'finally', 'raise', 'assert', 'lambda', 'yield',
            'True', 'False', 'None', 'self', 'cls', 'print', 'len', 'str',
            'int', 'float', 'list', 'dict', 'set', 'tuple', 'range', 'enumerate',
            'zip', 'map', 'filter', 'sum', 'max', 'min', 'abs', 'round', 'sorted'
        }
    
    def get_next_color(self):
        color = self.colors[self.color_index % len(self.colors)]
        self.color_index += 1
        return color
    
    def analyze_document(self, document):
        self.variables.clear()
        self.color_index = 0
        
        code = document.toPlainText()
        
        try:
            tree = ast.parse(code)
            visitor = VariableVisitor(self)
            visitor.visit(tree)
            
            # Aplica cores consistentes
            color_map = {}
            for var_name in self.variables.keys():
                if var_name not in color_map and var_name not in self.exceptions:
                    color_map[var_name] = self.get_next_color()
            
            for var_name, var_format in self.variables.items():
                if var_name in self.exceptions:
                    continue
                var_format.setForeground(QColor(color_map.get(var_name, "#DCDCAA")))
                
        except SyntaxError:
            # Fallback simples se o código tiver erro
            self._basic_analysis(code)
    
    def _basic_analysis(self, code):
        assignment_pattern = r'^(\s*)([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*'
        for line in code.split('\n'):
            match = re.match(assignment_pattern, line)
            if match:
                var_name = match.group(2)
                if var_name not in self.exceptions and var_name not in self.variables:
                    self.variables[var_name] = QTextCharFormat()
    
    def get_variable_format(self, var_name):
        if var_name in self.exceptions:
            return None
        return self.variables.get(var_name)

class VariableVisitor(ast.NodeVisitor):
    def __init__(self, analyzer):
        self.analyzer = analyzer
    
    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Load)):
            var_name = node.id
            if var_name not in self.analyzer.exceptions:
                if var_name not in self.analyzer.variables:
                    self.analyzer.variables[var_name] = QTextCharFormat()
        self.generic_visit(node)
    
    def visit_FunctionDef(self, node):
        for arg in node.args.args:
            if arg.arg not in self.analyzer.exceptions:
                if arg.arg not in self.analyzer.variables:
                    self.analyzer.variables[arg.arg] = QTextCharFormat()
        self.generic_visit(node)