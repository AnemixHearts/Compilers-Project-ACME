"""Paquete encargado del enlace del código intermedio ACME."""

from .linker import Linker, LinkerError

__all__ = ["Linker", "LinkerError"]
