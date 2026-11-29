"""Representación intermedia del programa ACME."""

from dataclasses import dataclass, field
from typing import Any

from .instruction import Instruction


@dataclass(frozen=True)
class Constant:
    """Constante tipada almacenada en la tabla del programa."""

    value: Any
    data_type: str


@dataclass
class IRProgram:
    """Código intermedio, constantes, símbolos y metadatos de ámbitos."""

    instructions: list[Instruction] = field(default_factory=list)
    constants: list[Constant] = field(default_factory=list)
    source_map: dict[int, int] = field(default_factory=dict)
    symbols: dict[str, Any] = field(default_factory=dict)
    symbol_scopes: dict[str, str | None] = field(default_factory=dict)
    scope_parents: dict[str, str | None] = field(default_factory=dict)

    VALID_TYPES = frozenset({"int", "real", "string", "bool"})

    def emit(self, opcode, *operands, line=1):
        """Agrega una instrucción y registra su línea de origen."""
        instruction = Instruction(opcode=opcode, operands=tuple(operands), line=line)
        index = len(self.instructions)
        self.instructions.append(instruction)
        self.source_map[index] = line
        return instruction

    def add_constant(self, value, data_type):
        """Agrega una constante tipada y devuelve su índice."""
        if data_type not in self.VALID_TYPES:
            raise ValueError(f"Tipo de constante no válido: {data_type}")

        for index, constant in enumerate(self.constants):
            if (
                constant.data_type == data_type
                and type(constant.value) is type(value)
                and constant.value == value
            ):
                return index

        self.constants.append(Constant(value, data_type))
        return len(self.constants) - 1

    def __repr__(self):
        return (
            f"IRProgram(instructions={len(self.instructions)}, "
            f"constants={len(self.constants)}, symbols={len(self.symbols)}, "
            f"scopes={len(self.scope_parents)})"
        )
