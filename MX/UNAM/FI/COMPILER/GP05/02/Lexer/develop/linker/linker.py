"""Enlazador del código intermedio de ACME.

Resuelve etiquetas simbólicas a índices de instrucción, valida las
referencias a constantes y símbolos, y calcula el almacenamiento lógico
de variables globales y locales.
"""

from collections import defaultdict

from ..models.instruction import Instruction
from ..models.ir_program import IRProgram, Constant
from ..models.linked_program import (
    LinkedProgram,
    LinkedSymbol,
    ScopeLayout,
)


class LinkerError(Exception):
    """Error de enlace con la línea fuente asociada."""

    def __init__(self, message, line=1):
        self.message = message
        self.line = line if isinstance(line, int) and line > 0 else 1
        super().__init__(f"Link error: {message} (línea {self.line}).")


class Linker:
    """Valida un IRProgram y produce un LinkedProgram ejecutable."""

    TYPE_SIZES = {
        "int": 4,
        "real": 8,
        "bool": 1,
        "string": 16,
    }

    BINARY_OPERATORS = frozenset({
        "+", "-", "*", "/", "<", ">", "<=", ">=", "==", "!="
    })
    VALID_TYPES = frozenset(TYPE_SIZES)

    def link(self, program):
        """Enlaza un programa intermedio o genera LinkerError."""
        if not isinstance(program, IRProgram):
            raise LinkerError("La entrada no es un IRProgram.")

        self._validate_constants(program)
        labels, executable_count = self._collect_labels(program)
        scopes, symbols, global_symbols, global_size = (
            self._resolve_storage(program)
        )

        linked = LinkedProgram(
            constants=list(program.constants),
            symbols=symbols,
            scopes=scopes,
            global_symbols=tuple(global_symbols),
            global_size=global_size,
            label_addresses=dict(labels),
        )

        active_scopes = []
        halt_positions = []

        for source_index, instruction in enumerate(program.instructions):
            if not isinstance(instruction, Instruction):
                raise LinkerError(
                    f"El elemento {source_index} no es una instrucción válida."
                )

            opcode = instruction.opcode
            operands = instruction.operands
            line = instruction.line

            if opcode == "LABEL":
                continue

            if opcode == "HALT":
                halt_positions.append(len(linked.instructions))
                self._require_operand_count(instruction, 0)

            elif opcode == "PUSH_CONST":
                self._require_operand_count(instruction, 1)
                constant_index = operands[0]
                if not self._is_index(constant_index):
                    raise LinkerError("Índice de constante inválido.", line)
                if constant_index >= len(program.constants):
                    raise LinkerError(
                        f"Constante fuera de rango: {constant_index}.", line
                    )

            elif opcode in ("LOAD", "STORE"):
                self._require_operand_count(instruction, 1)
                symbol_id = operands[0]
                if not isinstance(symbol_id, str) or symbol_id not in symbols:
                    raise LinkerError(
                        f"Referencia a símbolo no resuelta: {symbol_id!r}.", line
                    )
                symbol = symbols[symbol_id]
                if (
                    symbol.scope_id is not None
                    and symbol.scope_id not in active_scopes
                ):
                    raise LinkerError(
                        f"El símbolo '{symbol.name}' se utiliza fuera de su ámbito.",
                        line,
                    )

            elif opcode in ("JMP", "JMP_FALSE"):
                self._require_operand_count(instruction, 1)
                label = operands[0]
                if not isinstance(label, str) or label not in labels:
                    raise LinkerError(
                        f"Destino de salto inexistente: {label!r}.", line
                    )
                target = labels[label]
                if target < 0 or target >= executable_count:
                    raise LinkerError(
                        f"Destino de salto fuera del programa: {label!r}.", line
                    )
                instruction = Instruction(opcode, (target,), line)

            elif opcode == "BIN_OP":
                self._require_operand_count(instruction, 2)
                operator, result_type = operands
                if operator not in self.BINARY_OPERATORS:
                    raise LinkerError(
                        f"Operador binario no reconocido: {operator!r}.", line
                    )
                if result_type not in self.VALID_TYPES:
                    raise LinkerError(
                        f"Tipo de resultado no válido: {result_type!r}.", line
                    )

            elif opcode in ("UNARY_NOT", "UNARY_NEG"):
                self._require_operand_count(instruction, 1)
                operand_type = operands[0]
                if operand_type not in self.VALID_TYPES:
                    raise LinkerError(
                        f"Tipo de operador unario no válido: {operand_type!r}.",
                        line,
                    )
                if opcode == "UNARY_NOT" and operand_type != "bool":
                    raise LinkerError(
                        "UNARY_NOT requiere un operando bool.", line
                    )
                if opcode == "UNARY_NEG" and operand_type not in ("int", "real"):
                    raise LinkerError(
                        "UNARY_NEG requiere un operando int o real.", line
                    )

            elif opcode == "PRINT":
                self._require_operand_count(instruction, 1)
                count = operands[0]
                if not self._is_index(count) or count == 0:
                    raise LinkerError(
                        "PRINT requiere una cantidad positiva de argumentos.",
                        line,
                    )

            elif opcode == "ENTER_SCOPE":
                self._require_operand_count(instruction, 2)
                scope_id, kind = operands
                if not isinstance(scope_id, str) or scope_id not in scopes:
                    raise LinkerError(
                        f"Ámbito no declarado: {scope_id!r}.", line
                    )
                if not isinstance(kind, str) or not kind:
                    raise LinkerError("Tipo de ámbito inválido.", line)
                expected_parent = active_scopes[-1] if active_scopes else None
                if scopes[scope_id].parent != expected_parent:
                    raise LinkerError(
                        f"Jerarquía incorrecta para el ámbito '{scope_id}'.", line
                    )
                active_scopes.append(scope_id)

            elif opcode == "EXIT_SCOPE":
                self._require_operand_count(instruction, 1)
                scope_id = operands[0]
                if not active_scopes:
                    raise LinkerError(
                        f"Cierre de ámbito sin apertura: {scope_id!r}.", line
                    )
                if active_scopes[-1] != scope_id:
                    raise LinkerError(
                        f"Cierre de ámbito fuera de orden: {scope_id!r}.", line
                    )
                active_scopes.pop()

            else:
                raise LinkerError(f"Opcode desconocido: {opcode!r}.", line)

            linked_index = len(linked.instructions)
            linked.instructions.append(instruction)
            linked.source_map[linked_index] = line

        if active_scopes:
            raise LinkerError(
                f"El ámbito '{active_scopes[-1]}' quedó abierto sin EXIT_SCOPE."
            )

        if not linked.instructions or linked.instructions[-1].opcode != "HALT":
            raise LinkerError(
                "La última instrucción del programa debe ser HALT."
            )

        if halt_positions != [len(linked.instructions) - 1]:
            raise LinkerError(
                "HALT debe aparecer una sola vez y al final del programa."
            )

        # No se permiten etiquetas que apunten fuera de una instrucción real.
        for label, target in labels.items():
            if target >= len(linked.instructions):
                raise LinkerError(
                    f"La etiqueta '{label}' no apunta a una instrucción ejecutable."
                )

        return linked

    def _validate_constants(self, program):
        """Comprueba que la tabla contenga constantes tipadas válidas."""
        for index, constant in enumerate(program.constants):
            if not isinstance(constant, Constant):
                raise LinkerError(
                    f"La constante {index} no es un objeto Constant."
                )
            if constant.data_type not in self.VALID_TYPES:
                raise LinkerError(
                    f"Tipo inválido en la constante {index}: {constant.data_type!r}."
                )

            expected_types = {
                "int": int,
                "real": float,
                "string": str,
                "bool": bool,
            }
            if type(constant.value) is not expected_types[constant.data_type]:
                raise LinkerError(
                    f"El valor de la constante {index} no coincide con "
                    f"su tipo {constant.data_type!r}."
                )

    def _collect_labels(self, program):
        """Primera pasada: calcula la posición final de cada etiqueta."""
        labels = {}
        executable_count = 0

        for instruction in program.instructions:
            if not isinstance(instruction, Instruction):
                raise LinkerError("El programa contiene un objeto que no es Instruction.")

            if instruction.opcode == "LABEL":
                if len(instruction.operands) != 1:
                    raise LinkerError(
                        "LABEL debe contener exactamente una etiqueta.",
                        instruction.line,
                    )
                label = instruction.operands[0]
                if not isinstance(label, str) or not label:
                    raise LinkerError(
                        "Nombre de etiqueta inválido.", instruction.line
                    )
                if label in labels:
                    raise LinkerError(
                        f"Etiqueta duplicada: '{label}'.", instruction.line
                    )
                labels[label] = executable_count
            else:
                executable_count += 1

        return labels, executable_count

    def _resolve_storage(self, program):
        """Valida símbolos/ámbitos y calcula ranuras por marco."""
        scope_parents = program.scope_parents
        symbol_scopes = program.symbol_scopes
        raw_symbols = program.symbols

        if not isinstance(scope_parents, dict):
            raise LinkerError("La tabla de ámbitos está mal formada.")
        if not isinstance(symbol_scopes, dict):
            raise LinkerError("El mapa de ámbitos de símbolos está mal formado.")
        if not isinstance(raw_symbols, dict):
            raise LinkerError("La tabla de símbolos del IR está mal formada.")

        for scope_id, parent in scope_parents.items():
            if not isinstance(scope_id, str) or not scope_id:
                raise LinkerError("Identificador de ámbito inválido.")
            if parent is not None and parent not in scope_parents:
                raise LinkerError(
                    f"El ámbito '{scope_id}' referencia un padre inexistente."
                )
            if parent == scope_id:
                raise LinkerError(
                    f"El ámbito '{scope_id}' no puede ser su propio padre."
                )

        self._validate_scope_tree(scope_parents)

        if set(symbol_scopes) != set(raw_symbols):
            missing = set(raw_symbols) - set(symbol_scopes)
            extra = set(symbol_scopes) - set(raw_symbols)
            detail = []
            if missing:
                detail.append(f"sin ámbito: {sorted(missing)}")
            if extra:
                detail.append(f"símbolos inexistentes: {sorted(extra)}")
            raise LinkerError(
                "El mapa de ámbitos no coincide con la tabla de símbolos ("
                + "; ".join(detail) + ")."
            )

        grouped = defaultdict(list)
        resolved_symbols = {}
        used_addresses = {}

        for symbol_id, raw_symbol in raw_symbols.items():
            if not isinstance(symbol_id, str) or not symbol_id:
                raise LinkerError("Identificador de símbolo inválido.")

            scope_id = symbol_scopes[symbol_id]
            if scope_id is not None and scope_id not in scope_parents:
                raise LinkerError(
                    f"El símbolo '{symbol_id}' referencia un ámbito inexistente."
                )

            name = getattr(raw_symbol, "name", None)
            data_type = getattr(raw_symbol, "type", None)
            size = getattr(raw_symbol, "size", None)
            dimension = getattr(raw_symbol, "dimension", None)
            address = getattr(raw_symbol, "address", None)
            declaration_line = getattr(raw_symbol, "declaration_line", None)

            if not isinstance(name, str) or not name:
                raise LinkerError(f"El símbolo '{symbol_id}' no tiene nombre válido.")
            if data_type not in self.VALID_TYPES:
                raise LinkerError(
                    f"El símbolo '{name}' tiene tipo sin resolver: {data_type!r}.",
                    declaration_line or 1,
                )
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                raise LinkerError(
                    f"El tamaño del símbolo '{name}' no es válido.",
                    declaration_line or 1,
                )
            if size != self.TYPE_SIZES[data_type]:
                raise LinkerError(
                    f"El tamaño del símbolo '{name}' no coincide con su tipo.",
                    declaration_line or 1,
                )
            if dimension != 0:
                raise LinkerError(
                    f"La dimensión del símbolo '{name}' no es válida.",
                    declaration_line or 1,
                )
            if not isinstance(declaration_line, int) or declaration_line < 1:
                raise LinkerError(
                    f"El símbolo '{name}' no tiene línea de declaración.",
                )
            if not isinstance(address, str):
                raise LinkerError(
                    f"El símbolo '{name}' no tiene dirección lógica.", declaration_line
                )
            try:
                int(address, 16)
            except ValueError:
                raise LinkerError(
                    f"Dirección lógica inválida para '{name}': {address!r}.",
                    declaration_line,
                )
            if address in used_addresses:
                raise LinkerError(
                    f"Dirección lógica repetida entre '{name}' y "
                    f"'{used_addresses[address]}'.",
                    declaration_line,
                )
            used_addresses[address] = name
            grouped[scope_id].append((symbol_id, raw_symbol))

        scope_layouts = {}
        global_ids = []
        global_size = 0

        # El orden de inserción de dict conserva el orden de declaración.
        for scope_id, entries in grouped.items():
            offset = 0
            ids = []
            for slot, (symbol_id, raw_symbol) in enumerate(entries):
                linked_symbol = LinkedSymbol(
                    symbol_id=symbol_id,
                    name=raw_symbol.name,
                    data_type=raw_symbol.type,
                    size=raw_symbol.size,
                    dimension=raw_symbol.dimension,
                    address=raw_symbol.address,
                    declaration_line=raw_symbol.declaration_line,
                    scope_id=scope_id,
                    slot=slot,
                    offset=offset,
                )
                resolved_symbols[symbol_id] = linked_symbol
                ids.append(symbol_id)
                offset += raw_symbol.size

            if scope_id is None:
                global_ids = ids
                global_size = offset

        # Los ámbitos también se incluyen aunque no tengan variables.
        scope_kinds = self._collect_scope_kinds(program)
        for scope_id, parent in scope_parents.items():
            scope_layouts[scope_id] = ScopeLayout(
                scope_id=scope_id,
                parent=parent,
                kind=scope_kinds[scope_id],
                symbols=tuple(
                    symbol_id
                    for symbol_id, raw_symbol in grouped.get(scope_id, [])
                ),
                size_bytes=sum(
                    raw_symbol.size
                    for symbol_id, raw_symbol in grouped.get(scope_id, [])
                ),
            )

        return scope_layouts, resolved_symbols, global_ids, global_size

    def _collect_scope_kinds(self, program):
        kinds = {}
        for instruction in program.instructions:
            if instruction.opcode == "ENTER_SCOPE":
                if len(instruction.operands) != 2:
                    raise LinkerError(
                        "ENTER_SCOPE debe contener ámbito y tipo.", instruction.line
                    )
                scope_id, kind = instruction.operands
                if scope_id in kinds:
                    raise LinkerError(
                        f"El ámbito '{scope_id}' se abre más de una vez en el IR.",
                        instruction.line,
                    )
                kinds[scope_id] = kind

        missing = set(program.scope_parents) - set(kinds)
        extra = set(kinds) - set(program.scope_parents)
        if missing or extra:
            detail = []
            if missing:
                detail.append(f"sin ENTER_SCOPE: {sorted(missing)}")
            if extra:
                detail.append(f"no registrados: {sorted(extra)}")
            raise LinkerError("Definición de ámbitos inconsistente (" + "; ".join(detail) + ").")
        return kinds

    @staticmethod
    def _validate_scope_tree(scope_parents):
        """Rechaza ciclos en la relación padre-hijo de los ámbitos."""
        for scope_id in scope_parents:
            visited = set()
            current = scope_id
            while current is not None:
                if current in visited:
                    raise LinkerError(
                        f"Se detectó un ciclo en la jerarquía de ámbitos: '{scope_id}'."
                    )
                visited.add(current)
                current = scope_parents.get(current)

    @staticmethod
    def _require_operand_count(instruction, expected):
        if len(instruction.operands) != expected:
            raise LinkerError(
                f"{instruction.opcode} requiere {expected} operando(s), "
                f"recibió {len(instruction.operands)}.",
                instruction.line,
            )

    @staticmethod
    def _is_index(value):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
