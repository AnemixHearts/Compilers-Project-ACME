import unittest

from ..models.instruction import Instruction
from ..models.ir_program import IRProgram


class TestIRProgram(unittest.TestCase):

    def test_crear_instruccion(self):
        instruction = Instruction("PUSH_CONST", (0,), 3)
        self.assertEqual(instruction.opcode, "PUSH_CONST")
        self.assertEqual(instruction.operands, (0,))
        self.assertEqual(instruction.line, 3)

    def test_instruccion_invalida(self):
        with self.assertRaises(ValueError):
            Instruction("", (), 1)
        with self.assertRaises(ValueError):
            Instruction("HALT", (), 0)

    def test_emitir_instruccion(self):
        program = IRProgram()
        instruction = program.emit("PUSH_CONST", 0, line=5)
        self.assertEqual(len(program.instructions), 1)
        self.assertIs(program.instructions[0], instruction)
        self.assertEqual(program.source_map[0], 5)

    def test_agregar_constantes(self):
        program = IRProgram()
        first = program.add_constant(10, "int")
        second = program.add_constant(10, "int")
        self.assertEqual(first, 0)
        self.assertEqual(second, 0)
        self.assertEqual(len(program.constants), 1)

    def test_constantes_de_tipos_diferentes(self):
        program = IRProgram()
        integer = program.add_constant(1, "int")
        boolean = program.add_constant(True, "bool")
        self.assertEqual(integer, 0)
        self.assertEqual(boolean, 1)
        self.assertEqual(len(program.constants), 2)

    def test_rechazar_tipo_invalido(self):
        program = IRProgram()
        with self.assertRaises(ValueError):
            program.add_constant(10, "complex")


if __name__ == "__main__":
    unittest.main()
