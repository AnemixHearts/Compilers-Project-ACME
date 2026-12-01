"""Modelo inmutable de una instrucción de código intermedio."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Instruction:
    opcode: str
    operands: tuple[Any, ...] = ()
    line: int = 1

    def __post_init__(self):
        if not isinstance(self.opcode, str) or not self.opcode.strip():
            raise ValueError("El opcode debe ser una cadena válida.")

        if not isinstance(self.operands, tuple):
            if isinstance(self.operands, (str, bytes)):
                raise TypeError("Los operandos deben proporcionarse como una tupla.")
            object.__setattr__(self, "operands", tuple(self.operands))

        if not isinstance(self.line, int) or self.line < 1:
            raise ValueError("La línea debe ser un entero positivo.")

    def __repr__(self):
        operands_text = ", ".join(map(str, self.operands))
        return f"{self.opcode} {operands_text} [línea {self.line}]"
