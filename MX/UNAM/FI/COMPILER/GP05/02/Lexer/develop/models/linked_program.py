"""Representación del programa después de resolver sus referencias."""

from dataclasses import dataclass, field
from typing import Any

from .instruction import Instruction
from .ir_program import Constant


@dataclass(frozen=True)
class LinkedSymbol:
    """Ubicación de almacenamiento resuelta para una declaración."""

    symbol_id: str
    name: str
    data_type: str
    size: int
    dimension: int
    address: str
    declaration_line: int
    scope_id: str | None
    slot: int
    offset: int


@dataclass(frozen=True)
class ScopeLayout:
    """Distribución de las variables de un marco local."""

    scope_id: str
    parent: str | None
    kind: str
    symbols: tuple[str, ...]
    size_bytes: int


@dataclass
class LinkedProgram:
    """Programa ejecutable con saltos y almacenamiento resueltos."""

    instructions: list[Instruction] = field(default_factory=list)
    constants: list[Constant] = field(default_factory=list)
    source_map: dict[int, int] = field(default_factory=dict)
    symbols: dict[str, LinkedSymbol] = field(default_factory=dict)
    scopes: dict[str, ScopeLayout] = field(default_factory=dict)
    global_symbols: tuple[str, ...] = ()
    global_size: int = 0
    label_addresses: dict[str, int] = field(default_factory=dict)

    def __repr__(self):
        return (
            f"LinkedProgram(instructions={len(self.instructions)}, "
            f"constants={len(self.constants)}, symbols={len(self.symbols)}, "
            f"scopes={len(self.scopes)})"
        )
