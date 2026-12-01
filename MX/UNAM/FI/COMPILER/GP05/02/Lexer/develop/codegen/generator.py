"""Generador de código intermedio para ACME.

Traduce el árbol validado por Parser y SDT a instrucciones de máquina
 de pila. Las etiquetas permanecen simbólicas hasta la etapa Linker.
"""

from ..models.ast_node import ASTNode
from ..models.ir_program import IRProgram


class CodeGenerationError(Exception):
    """Error detectado durante la traducción a código intermedio."""

    def __init__(self, message, line=1):
        super().__init__(message)
        self.line = line or 1


class CodeGenerator:
    """Traduce el árbol validado por Parser y SDT a una IR de pila."""

    def __init__(self):
        self.program = IRProgram()
        self._symbol_ids = {}
        self._label_counter = 0
        self._scope_counter = 0
        self._scope_stack = []

    def generate(self, root):
        """Genera un IRProgram a partir de un árbol semánticamente validado."""
        if not isinstance(root, ASTNode):
            raise CodeGenerationError("La raíz no es un ASTNode.")

        self.program = IRProgram()
        self._symbol_ids = {}
        self._label_counter = 0
        self._scope_counter = 0
        self._scope_stack = []

        self._generate_node(root)
        self.program.emit("HALT", line=self._node_line(root))
        return self.program

    @staticmethod
    def _node_line(node):
        return getattr(node, "line", 1) or 1

    def _fail(self, message, node):
        raise CodeGenerationError(message, self._node_line(node))

    def _new_label(self, prefix="L"):
        label = f"{prefix}{self._label_counter}"
        self._label_counter += 1
        return label

    def _new_scope(self, prefix="B"):
        scope_id = f"{prefix}{self._scope_counter}"
        self._scope_counter += 1
        parent = self._scope_stack[-1] if self._scope_stack else None
        self.program.scope_parents[scope_id] = parent
        return scope_id

    def _register_symbol(self, identifier_node):
        """Asigna un ID estable a la declaración referenciada por el AST."""
        symbol = getattr(identifier_node, "symbol_ref", None)
        if symbol is None:
            self._fail(
                "El identificador no tiene symbol_ref; primero debe ejecutarse el SDT.",
                identifier_node
            )

        key = id(symbol)
        if key not in self._symbol_ids:
            symbol_id = f"S{len(self._symbol_ids)}"
            self._symbol_ids[key] = symbol_id
            self.program.symbols[symbol_id] = symbol
            self.program.symbol_scopes[symbol_id] = (
                self._scope_stack[-1] if self._scope_stack else None
            )
        return self._symbol_ids[key]

    def _generate_node(self, node):
        symbol = node.symbol

        if symbol == "Program":
            for child in node.children:
                self._generate_node(child)
            return

        if symbol == "StmtList":
            if not node.children:
                return
            if len(node.children) != 2:
                self._fail("Estructura inválida de StmtList.", node)
            self._generate_node(node.children[0])
            self._generate_node(node.children[1])
            return

        if symbol == "Stmt":
            if len(node.children) != 1:
                self._fail("Estructura inválida de Stmt.", node)
            self._generate_node(node.children[0])
            return

        if symbol == "DeclStmt":
            self._generate_declaration(node)
            return

        if symbol in ("AssignStmt", "ForUpdate"):
            self._generate_assignment(node)
            return

        if symbol == "PrintStmt":
            self._generate_print(node)
            return

        if symbol == "IfStmt":
            self._generate_if(node)
            return

        if symbol == "WhileStmt":
            self._generate_while(node)
            return

        if symbol == "ForStmt":
            self._generate_for(node)
            return

        self._fail(f"Generación no soportada para '{symbol}'.", node)

    def _generate_declaration(self, node):
        # DeclStmt -> Type Identifier DeclRest ;
        if len(node.children) != 4:
            self._fail("Estructura inválida de declaración.", node)

        identifier_node = node.children[1]
        rest_node = node.children[2]
        symbol_id = self._register_symbol(identifier_node)

        if not rest_node.children:
            # La VM reservará la ranura al entrar al ámbito.
            return

        if len(rest_node.children) != 2:
            self._fail("Inicializador de declaración inválido.", rest_node)

        self._generate_expression(rest_node.children[1])
        self.program.emit("STORE", symbol_id, line=self._node_line(identifier_node))

    def _generate_assignment(self, node):
        if len(node.children) < 3:
            self._fail("Estructura inválida de asignación.", node)

        identifier_node = node.children[0]
        expression = node.children[2]
        symbol_id = self._register_symbol(identifier_node)
        self._generate_expression(expression)
        self.program.emit("STORE", symbol_id, line=self._node_line(identifier_node))

    def _generate_for_init(self, node):
        # ForInit -> Type Identifier = E | Identifier = E
        if not node.children:
            self._fail("Inicialización de for vacía.", node)
        if node.children[0].symbol == "Type":
            if len(node.children) != 4:
                self._fail("Declaración inválida en ForInit.", node)
            identifier_node = node.children[1]
            expression = node.children[3]
            symbol_id = self._register_symbol(identifier_node)
            self._generate_expression(expression)
            self.program.emit("STORE", symbol_id, line=self._node_line(identifier_node))
            return
        self._generate_assignment(node)

    def _generate_print(self, node):
        if len(node.children) != 6:
            self._fail("Estructura inválida de printf.", node)

        expressions = [node.children[2]]
        expressions.extend(self._collect_arguments(node.children[3]))
        for expression in expressions:
            self._generate_expression(expression)

        self.program.emit(
            "PRINT", len(expressions), line=self._node_line(node.children[0])
        )

    def _collect_arguments(self, node):
        expressions = []
        current = node
        while current.children:
            if len(current.children) != 3:
                self._fail("Estructura inválida de ArgList.", current)
            expressions.append(current.children[1])
            current = current.children[2]
        return expressions

    def _generate_scoped_block(self, stmt_list_node, kind="block"):
        scope_id = self._new_scope()
        line = self._node_line(stmt_list_node)
        self.program.emit("ENTER_SCOPE", scope_id, kind, line=line)
        self._scope_stack.append(scope_id)
        try:
            self._generate_node(stmt_list_node)
        finally:
            self._scope_stack.pop()
        self.program.emit("EXIT_SCOPE", scope_id, line=line)

    def _generate_if(self, node):
        # IfStmt -> if ( E ) { StmtList } ElsePart
        if len(node.children) != 8:
            self._fail("Estructura inválida de if.", node)

        condition = node.children[2]
        then_body = node.children[5]
        else_part = node.children[7]
        else_exists = bool(else_part.children)

        else_label = self._new_label("L_else") if else_exists else self._new_label("L_end_if")
        end_label = self._new_label("L_end_if") if else_exists else else_label

        self._generate_expression(condition)
        self.program.emit("JMP_FALSE", else_label, line=self._node_line(node.children[0]))
        self._generate_scoped_block(then_body, kind="if")

        if else_exists:
            self.program.emit("JMP", end_label, line=self._node_line(node))
            self.program.emit("LABEL", else_label, line=self._node_line(else_part))
            if len(else_part.children) != 4:
                self._fail("Estructura inválida de else.", else_part)
            self._generate_scoped_block(else_part.children[2], kind="else")

        self.program.emit("LABEL", end_label, line=self._node_line(node))

    def _generate_while(self, node):
        # WhileStmt -> while ( E ) { StmtList }
        if len(node.children) != 7:
            self._fail("Estructura inválida de while.", node)

        start_label = self._new_label("L_while_start")
        end_label = self._new_label("L_while_end")

        self.program.emit("LABEL", start_label, line=self._node_line(node.children[0]))
        self._generate_expression(node.children[2])
        self.program.emit("JMP_FALSE", end_label, line=self._node_line(node.children[0]))
        self._generate_scoped_block(node.children[5], kind="while")
        self.program.emit("JMP", start_label, line=self._node_line(node.children[0]))
        self.program.emit("LABEL", end_label, line=self._node_line(node))

    def _generate_for(self, node):
        # ForStmt -> for ( ForInit ; E ; ForUpdate ) { StmtList }
        if len(node.children) != 11:
            self._fail("Estructura inválida de for.", node)

        loop_scope = self._new_scope("B_for")
        line = self._node_line(node.children[0])
        self.program.emit("ENTER_SCOPE", loop_scope, "for", line=line)
        self._scope_stack.append(loop_scope)
        try:
            self._generate_for_init(node.children[2])

            start_label = self._new_label("L_for_start")
            end_label = self._new_label("L_for_end")
            self.program.emit("LABEL", start_label, line=line)
            self._generate_expression(node.children[4])
            self.program.emit("JMP_FALSE", end_label, line=line)
            self._generate_scoped_block(node.children[9], kind="for_body")
            self._generate_assignment(node.children[6])
            self.program.emit("JMP", start_label, line=line)
            self.program.emit("LABEL", end_label, line=line)
        finally:
            self._scope_stack.pop()
        self.program.emit("EXIT_SCOPE", loop_scope, line=line)

    def _generate_expression(self, node):
        if node.symbol == "F":
            self._generate_factor(node)
            return
        if node.symbol not in ("E", "R", "A", "T"):
            self._fail(f"Nodo de expresión desconocido: '{node.symbol}'.", node)
        if len(node.children) != 2:
            self._fail(f"Estructura inválida en {node.symbol}.", node)
        left_node, tail_node = node.children
        self._generate_expression(left_node)
        self._generate_operator_tail(tail_node)

    def _generate_operator_tail(self, tail_node):
        current = tail_node
        while current.children:
            if len(current.children) != 3:
                self._fail("Cadena de operadores inválida.", current)
            operator_node, right_node, next_tail = current.children
            operator = operator_node.symbol

            if operator in ("and", "or"):
                self._generate_short_circuit(operator, right_node, operator_node)
            else:
                self._generate_expression(right_node)
                result_type = current.data_type
                if result_type == "void":
                    self._fail("El SDT no asignó el tipo resultante a la expresión.", current)
                self.program.emit(
                    "BIN_OP", operator, result_type,
                    line=self._node_line(operator_node)
                )
            current = next_tail

    def _generate_short_circuit(self, operator, right_node, operator_node):
        """Genera and/or con saltos; cada rama deja un booleano en la pila."""
        end_label = self._new_label("L_logic_end")

        if operator == "and":
            false_label = self._new_label("L_and_false")
            self.program.emit("JMP_FALSE", false_label, line=self._node_line(operator_node))
            self._generate_expression(right_node)
            self.program.emit("JMP", end_label, line=self._node_line(operator_node))
            self.program.emit("LABEL", false_label, line=self._node_line(operator_node))
            false_index = self.program.add_constant(False, "bool")
            self.program.emit("PUSH_CONST", false_index, line=self._node_line(operator_node))
        else:
            right_label = self._new_label("L_or_right")
            true_index = self.program.add_constant(True, "bool")
            self.program.emit("JMP_FALSE", right_label, line=self._node_line(operator_node))
            self.program.emit("PUSH_CONST", true_index, line=self._node_line(operator_node))
            self.program.emit("JMP", end_label, line=self._node_line(operator_node))
            self.program.emit("LABEL", right_label, line=self._node_line(operator_node))
            self._generate_expression(right_node)

        self.program.emit("LABEL", end_label, line=self._node_line(operator_node))

    def _generate_factor(self, node):
        if not node.children:
            self._fail("Factor vacío.", node)
        first = node.children[0]

        if first.symbol == "Constants":
            self._generate_constant(first)
            return
        if first.symbol == "Literals":
            self._generate_literal(first)
            return
        if first.symbol == "Identifier":
            symbol_id = self._register_symbol(first)
            self.program.emit("LOAD", symbol_id, line=self._node_line(first))
            return
        if first.symbol in ("not", "-"):
            if len(node.children) != 2:
                self._fail(f"Operador unario '{first.symbol}' inválido.", first)
            self._generate_expression(node.children[1])
            opcode = "UNARY_NOT" if first.symbol == "not" else "UNARY_NEG"
            self.program.emit(opcode, node.data_type, line=self._node_line(first))
            return
        if first.symbol == "(":
            if len(node.children) != 3:
                self._fail("Expresión entre paréntesis inválida.", node)
            self._generate_expression(node.children[1])
            return
        self._fail(f"Factor no reconocido: '{first.symbol}'.", first)

    def _generate_constant(self, node):
        token = node.token
        if token is None:
            self._fail("Constante sin token asociado.", node)
        if token.tipo == "INTEGER":
            value, data_type = int(token.lexema), "int"
        elif token.tipo == "REAL_NUMBER":
            value, data_type = float(token.lexema), "real"
        else:
            self._fail(f"Constante numérica no soportada: {token.lexema}.", node)
        index = self.program.add_constant(value, data_type)
        self.program.emit("PUSH_CONST", index, line=token.linea)

    def _generate_literal(self, node):
        token = node.token
        if token is None:
            self._fail("Literal sin token asociado.", node)
        if token.tipo == "STRING_LITERAL":
            value, data_type = token.lexema[1:-1], "string"
        elif token.tipo == "BOOL_LITERAL":
            value, data_type = token.lexema == "True", "bool"
        else:
            self._fail(f"Literal no soportado: {token.lexema}.", node)
        index = self.program.add_constant(value, data_type)
        self.program.emit("PUSH_CONST", index, line=token.linea)
