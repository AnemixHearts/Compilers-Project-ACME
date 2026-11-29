"""Máquina virtual de pila para ejecutar programas enlazados de ACME.

La VM consume exclusivamente LinkedProgram: el Linker ya debe haber
resuelto etiquetas, referencias a símbolos, constantes y marcos.
"""

from dataclasses import dataclass
from typing import Any

from ..models.linked_program import LinkedProgram

INT_MIN = -(2 ** 31)
INT_MAX = (2 ** 31) - 1


class VMRuntimeError(Exception):
    """Error durante la ejecución, asociado a una línea fuente."""

    def __init__(self, message: str, line: int = 1):
        self.message = message
        self.line = line if isinstance(line, int) and line > 0 else 1
        super().__init__(f"Runtime error: {message} (línea {self.line}).")


@dataclass(frozen=True)
class ExecutionResult:
    """Resultado de ejecución; conserva la salida anterior a un fallo."""

    success: bool
    output: str
    error_message: str | None = None
    error_line: int | None = None
    steps: int = 0

    @property
    def error(self):
        if self.error_message is None:
            return None
        return {
            "stage": "runtime",
            "message": self.error_message,
            "line": self.error_line,
        }


@dataclass(frozen=True)
class _RuntimeValue:
    value: Any
    data_type: str
    pending_integer_literal: bool = False


@dataclass
class _Cell:
    data_type: str
    initialized: bool = False
    value: Any = None


@dataclass
class _Frame:
    scope_id: str | None
    cells: dict[str, _Cell]


class VirtualMachine:
    """Interpreta instrucciones tipadas de un LinkedProgram."""

    def __init__(self, max_steps: int = 1_000_000):
        if not isinstance(max_steps, int) or isinstance(max_steps, bool) or max_steps <= 0:
            raise ValueError("max_steps debe ser un entero positivo.")
        self.max_steps = max_steps
        self._reset()

    def _reset(self):
        self.pc = 0
        self.stack: list[_RuntimeValue] = []
        self.frames: list[_Frame] = []
        self.output: list[str] = []
        self.steps = 0
        self.program: LinkedProgram | None = None

    def execute(self, program: LinkedProgram) -> ExecutionResult:
        """Ejecuta un LinkedProgram y devuelve salida o diagnóstico runtime."""
        if not isinstance(program, LinkedProgram):
            raise TypeError("VirtualMachine requiere un objeto LinkedProgram.")

        self._reset()
        self.program = program
        self.frames = [self._create_global_frame(program)]

        try:
            self._run()
            return ExecutionResult(True, "".join(self.output), steps=self.steps)
        except VMRuntimeError as error:
            return ExecutionResult(
                False,
                "".join(self.output),
                error_message=error.message,
                error_line=error.line,
                steps=self.steps,
            )

    run = execute

    def _create_global_frame(self, program: LinkedProgram) -> _Frame:
        cells = {}
        for symbol_id in program.global_symbols:
            symbol = program.symbols[symbol_id]
            cells[symbol_id] = _Cell(data_type=symbol.data_type)
        return _Frame(scope_id=None, cells=cells)

    def _run(self):
        instructions = self.program.instructions

        while self.pc < len(instructions):
            instruction = instructions[self.pc]
            line = instruction.line or self.program.source_map.get(self.pc, 1)

            if self.steps >= self.max_steps:
                raise VMRuntimeError(
                    f"Se excedió el límite de {self.max_steps} instrucciones.", line
                )

            self.steps += 1
            opcode = instruction.opcode
            operands = instruction.operands
            advance = True

            if opcode == "PUSH_CONST":
                self._push_constant(operands[0], line)

            elif opcode == "LOAD":
                symbol_id = operands[0]
                cell = self._find_cell(symbol_id, line)
                if not cell.initialized:
                    symbol = self.program.symbols[symbol_id]
                    raise VMRuntimeError(
                        f"La variable '{symbol.name}' se leyó sin inicializar.", line
                    )
                self.stack.append(_RuntimeValue(cell.value, cell.data_type))

            elif opcode == "STORE":
                symbol_id = operands[0]
                value = self._pop(line, "STORE")
                symbol = self.program.symbols[symbol_id]
                if value.data_type != symbol.data_type:
                    raise VMRuntimeError(
                        f"Tipo incompatible al almacenar en '{symbol.name}'.", line
                    )
                self._validate_value_range(value, line)
                cell = self._find_cell(symbol_id, line)
                cell.value = value.value
                cell.initialized = True

            elif opcode == "BIN_OP":
                operator, result_type = operands
                right = self._pop(line, "BIN_OP")
                left = self._pop(line, "BIN_OP")
                self.stack.append(
                    self._binary_operation(left, operator, right, result_type, line)
                )

            elif opcode == "UNARY_NOT":
                operand_type = operands[0]
                operand = self._pop(line, "UNARY_NOT")
                if operand.data_type != operand_type or operand_type != "bool":
                    raise VMRuntimeError("UNARY_NOT requiere un valor bool.", line)
                self.stack.append(_RuntimeValue(not operand.value, "bool"))

            elif opcode == "UNARY_NEG":
                operand_type = operands[0]
                operand = self._pop(line, "UNARY_NEG")
                if operand.data_type != operand_type or operand_type not in ("int", "real"):
                    raise VMRuntimeError("UNARY_NEG requiere un valor int o real.", line)
                if operand_type == "int":
                    result_value = -operand.value
                    self._check_int_range(result_value, line)
                    self.stack.append(_RuntimeValue(result_value, "int"))
                else:
                    self.stack.append(_RuntimeValue(-operand.value, "real"))

            elif opcode == "JMP":
                self.pc = operands[0]
                advance = False

            elif opcode == "JMP_FALSE":
                condition = self._pop(line, "JMP_FALSE")
                if condition.data_type != "bool" or type(condition.value) is not bool:
                    raise VMRuntimeError("JMP_FALSE requiere una condición bool.", line)
                if not condition.value:
                    self.pc = operands[0]
                    advance = False

            elif opcode == "ENTER_SCOPE":
                self._enter_scope(operands[0], line)

            elif opcode == "EXIT_SCOPE":
                self._exit_scope(operands[0], line)

            elif opcode == "PRINT":
                self._print(operands[0], line)

            elif opcode == "HALT":
                if self.stack:
                    raise VMRuntimeError(
                        "La pila de operandos no quedó vacía al terminar el programa.", line
                    )
                if len(self.frames) != 1:
                    raise VMRuntimeError(
                        "Quedaron ámbitos abiertos al terminar el programa.", line
                    )
                return

            else:
                raise VMRuntimeError(f"Opcode no reconocido: {opcode!r}.", line)

            if advance:
                self.pc += 1

        raise VMRuntimeError("El programa terminó sin ejecutar HALT.", 1)

    def _push_constant(self, index: int, line: int):
        if not isinstance(index, int) or isinstance(index, bool):
            raise VMRuntimeError("Índice de constante inválido.", line)
        if index < 0 or index >= len(self.program.constants):
            raise VMRuntimeError(f"Constante fuera de rango: {index}.", line)

        constant = self.program.constants[index]
        pending_candidate = False
        if constant.data_type == "int":
            value = constant.value
            if value < INT_MIN or value > INT_MAX:
                next_is_negation = (
                    self.pc + 1 < len(self.program.instructions)
                    and self.program.instructions[self.pc + 1].opcode == "UNARY_NEG"
                )
                if not next_is_negation:
                    self._check_int_range(value, line)
                pending_candidate = True

        self.stack.append(
            _RuntimeValue(constant.value, constant.data_type, pending_candidate)
        )

    def _binary_operation(self, left, operator, right, result_type, line):
        self._validate_value_range(left, line)
        self._validate_value_range(right, line)
        if left.data_type != right.data_type:
            raise VMRuntimeError("Los operandos de BIN_OP tienen tipos distintos.", line)

        data_type = left.data_type
        a, b = left.value, right.value
        try:
            if operator == "+":
                value = a + b
            elif operator == "-":
                value = a - b
            elif operator == "*":
                value = a * b
            elif operator == "/":
                if b == 0:
                    raise VMRuntimeError("División entre cero.", line)
                if data_type == "int":
                    quotient = abs(a) // abs(b)
                    value = -quotient if (a < 0) != (b < 0) else quotient
                else:
                    value = a / b
            elif operator == "<":
                value = a < b
            elif operator == ">":
                value = a > b
            elif operator == "<=":
                value = a <= b
            elif operator == ">=":
                value = a >= b
            elif operator == "==":
                value = a == b
            elif operator == "!=":
                value = a != b
            else:
                raise VMRuntimeError(f"Operador binario desconocido: {operator!r}.", line)
        except (OverflowError, ZeroDivisionError) as error:
            raise VMRuntimeError(
                f"No se pudo ejecutar '{operator}': {error}.", line
            ) from error

        if result_type == "bool":
            if type(value) is not bool:
                raise VMRuntimeError("La operación no produjo un resultado bool.", line)
            return _RuntimeValue(value, "bool")

        if result_type != data_type:
            raise VMRuntimeError("Tipo de resultado inconsistente en BIN_OP.", line)
        result = _RuntimeValue(value, result_type)
        self._validate_value_range(result, line)
        return result

    def _enter_scope(self, scope_id: str, line: int):
        layout = self.program.scopes.get(scope_id)
        if layout is None:
            raise VMRuntimeError(f"Ámbito no enlazado: {scope_id!r}.", line)
        active_parent = self.frames[-1].scope_id if len(self.frames) > 1 else None
        if layout.parent != active_parent:
            raise VMRuntimeError(
                f"El ámbito '{scope_id}' no corresponde al ámbito activo.", line
            )
        cells = {}
        for symbol_id in layout.symbols:
            symbol = self.program.symbols.get(symbol_id)
            if symbol is None:
                raise VMRuntimeError(
                    f"Símbolo '{symbol_id}' ausente del programa enlazado.", line
                )
            cells[symbol_id] = _Cell(data_type=symbol.data_type)
        self.frames.append(_Frame(scope_id=scope_id, cells=cells))

    def _exit_scope(self, scope_id: str, line: int):
        if len(self.frames) <= 1:
            raise VMRuntimeError("EXIT_SCOPE sin un marco local activo.", line)
        if self.frames[-1].scope_id != scope_id:
            raise VMRuntimeError(f"Cierre de ámbito fuera de orden: {scope_id!r}.", line)
        self.frames.pop()

    def _find_cell(self, symbol_id: str, line: int) -> _Cell:
        symbol = self.program.symbols.get(symbol_id)
        if symbol is None:
            raise VMRuntimeError(f"Símbolo no resuelto: {symbol_id!r}.", line)
        if symbol.scope_id is None:
            cell = self.frames[0].cells.get(symbol_id)
        else:
            cell = None
            for frame in reversed(self.frames[1:]):
                if frame.scope_id == symbol.scope_id:
                    cell = frame.cells.get(symbol_id)
                    break
        if cell is None:
            raise VMRuntimeError(
                f"La variable '{symbol.name}' no está en un marco activo.", line
            )
        return cell

    def _print(self, count: int, line: int):
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            raise VMRuntimeError("PRINT requiere una cantidad positiva de argumentos.", line)
        if len(self.stack) < count:
            raise VMRuntimeError("La pila no contiene todos los argumentos de PRINT.", line)
        values = [self._pop(line, "PRINT") for _ in range(count)]
        values.reverse()
        for value in values:
            self._validate_value_range(value, line)
        self.output.append(" ".join(self._format_value(value) for value in values) + "\n")

    @staticmethod
    def _format_value(value: _RuntimeValue) -> str:
        if value.data_type == "bool":
            return "True" if value.value else "False"
        return str(value.value)

    def _pop(self, line: int, operation: str) -> _RuntimeValue:
        if not self.stack:
            raise VMRuntimeError(f"Desbordamiento de pila al ejecutar {operation}.", line)
        return self.stack.pop()

    @staticmethod
    def _check_int_range(value: int, line: int):
        if type(value) is not int or value < INT_MIN or value > INT_MAX:
            raise VMRuntimeError(
                f"Desbordamiento de entero de 32 bits: {value}.", line
            )

    def _validate_value_range(self, value: _RuntimeValue, line: int):
        if value.data_type == "int":
            self._check_int_range(value.value, line)
