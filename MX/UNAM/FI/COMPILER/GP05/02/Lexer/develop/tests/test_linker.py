import unittest
from types import SimpleNamespace

from ..models.instruction import Instruction
from ..models.ir_program import IRProgram
from ..models.linked_program import LinkedProgram
from ..linker.linker import Linker, LinkerError
from ..codegen.generator import CodeGenerator
from ..lexer.scanner import Scanner
from ..parser.ll1_parser import LL1Parser
from ..sdt.analyzer import SDTAnalyzer


class TestLinkerUnit(unittest.TestCase):

    def setUp(self):
        self.linker = Linker()

    def test_resuelve_salto_y_elimina_etiqueta(self):
        program = IRProgram()
        program.emit("JMP", "L_END", line=2)
        program.emit("PUSH_CONST", 0, line=3)
        program.emit("LABEL", "L_END", line=4)
        program.emit("HALT", line=5)
        program.add_constant(7, "int")

        linked = self.linker.link(program)

        self.assertIsInstance(linked, LinkedProgram)
        self.assertEqual(len(linked.instructions), 3)
        self.assertEqual(linked.instructions[0].operands, (2,))
        self.assertEqual(linked.label_addresses["L_END"], 2)
        self.assertNotIn("LABEL", [i.opcode for i in linked.instructions])
        self.assertEqual(linked.source_map, {0: 2, 1: 3, 2: 5})

    def test_resuelve_salto_condicional(self):
        program = IRProgram()
        index = program.add_constant(False, "bool")
        program.emit("PUSH_CONST", index, line=1)
        program.emit("JMP_FALSE", "L_FALSE", line=1)
        program.emit("HALT", line=2)
        program.emit("LABEL", "L_FALSE", line=3)
        # Esta etiqueta apunta al límite posterior, por lo que no es válida.
        with self.assertRaisesRegex(LinkerError, "fuera del programa|no apunta"):
            self.linker.link(program)

    def test_rechaza_etiqueta_duplicada(self):
        program = IRProgram()
        program.emit("LABEL", "L0")
        program.emit("LABEL", "L0")
        program.emit("HALT")
        with self.assertRaisesRegex(LinkerError, "duplicada"):
            self.linker.link(program)

    def test_rechaza_destino_inexistente(self):
        program = IRProgram()
        program.emit("JMP", "L_NO_EXISTE", line=7)
        program.emit("HALT", line=8)
        with self.assertRaisesRegex(LinkerError, "inexistente"):
            self.linker.link(program)

    def test_rechaza_constante_fuera_de_rango(self):
        program = IRProgram()
        program.emit("PUSH_CONST", 3, line=4)
        program.emit("HALT", line=4)
        with self.assertRaisesRegex(LinkerError, "fuera de rango"):
            self.linker.link(program)

    def test_rechaza_simbolo_no_resuelto(self):
        program = IRProgram()
        program.emit("LOAD", "S99", line=6)
        program.emit("HALT", line=6)
        with self.assertRaisesRegex(LinkerError, "no resuelta"):
            self.linker.link(program)

    def test_resuelve_almacenamiento_global(self):
        program = IRProgram()
        program.add_constant(10, "int")
        symbol = SimpleNamespace(
            name="x", type="int", size=4, dimension=0,
            address="0x1000", declaration_line=1
        )
        program.symbols["S0"] = symbol
        program.symbol_scopes["S0"] = None
        program.emit("PUSH_CONST", 0, line=1)
        program.emit("STORE", "S0", line=1)
        program.emit("LOAD", "S0", line=2)
        program.emit("PRINT", 1, line=2)
        program.emit("HALT", line=2)

        linked = self.linker.link(program)

        self.assertEqual(linked.global_symbols, ("S0",))
        self.assertEqual(linked.global_size, 4)
        self.assertEqual(linked.symbols["S0"].address, "0x1000")
        self.assertEqual(linked.symbols["S0"].offset, 0)

    def test_resuelve_almacenamiento_local(self):
        program = IRProgram()
        program.add_constant(3, "int")
        program.scope_parents["B0"] = None
        program.symbol_scopes["S0"] = "B0"
        program.symbols["S0"] = SimpleNamespace(
            name="local", type="int", size=4, dimension=0,
            address="0x1000", declaration_line=2
        )
        program.emit("ENTER_SCOPE", "B0", "if", line=1)
        program.emit("PUSH_CONST", 0, line=2)
        program.emit("STORE", "S0", line=2)
        program.emit("LOAD", "S0", line=3)
        program.emit("PRINT", 1, line=3)
        program.emit("EXIT_SCOPE", "B0", line=4)
        program.emit("HALT", line=5)

        linked = self.linker.link(program)

        self.assertEqual(linked.scopes["B0"].symbols, ("S0",))
        self.assertEqual(linked.scopes["B0"].size_bytes, 4)
        self.assertEqual(linked.symbols["S0"].scope_id, "B0")

    def test_rechaza_uso_fuera_de_ambito(self):
        program = IRProgram()
        program.scope_parents["B0"] = None
        program.symbol_scopes["S0"] = "B0"
        program.symbols["S0"] = SimpleNamespace(
            name="local", type="int", size=4, dimension=0,
            address="0x1000", declaration_line=1
        )
        # El símbolo existe, pero se intenta leer antes de abrir B0.
        program.emit("LOAD", "S0", line=5)
        program.emit("ENTER_SCOPE", "B0", "block", line=5)
        program.emit("EXIT_SCOPE", "B0", line=5)
        program.emit("HALT", line=5)

        with self.assertRaisesRegex(LinkerError, "fuera de su ámbito"):
            self.linker.link(program)

    def test_rechaza_programa_sin_halt_final(self):
        program = IRProgram()
        program.add_constant(1, "int")
        program.emit("PUSH_CONST", 0, line=1)
        with self.assertRaisesRegex(LinkerError, "debe ser HALT"):
            self.linker.link(program)

    def test_rechaza_instruccion_despues_de_halt(self):
        program = IRProgram()
        program.emit("HALT", line=1)
        program.emit("PRINT", 1, line=2)
        with self.assertRaisesRegex(LinkerError, "debe ser HALT"):
            self.linker.link(program)

    def test_rechaza_cierre_de_ambito_fuera_de_orden(self):
        program = IRProgram()
        program.emit("EXIT_SCOPE", "B0", line=3)
        program.emit("HALT", line=4)
        with self.assertRaisesRegex(LinkerError, "sin apertura"):
            self.linker.link(program)


class TestLinkerIntegration(unittest.TestCase):

    def compile_to_ir(self, source):
        scanner = Scanner(source)
        tokens = scanner.escanear()
        if scanner.errores:
            self.fail(f"Errores léxicos inesperados: {scanner.errores}")

        parser = LL1Parser()
        parse_ok, root, syntax_line = parser.parse(tokens)
        self.assertTrue(
            parse_ok,
            f"Error sintáctico en línea {syntax_line}: {parser.error_message}"
        )

        analyzer = SDTAnalyzer(scanner.symbol_table)
        sdt_ok, sdt_line = analyzer.verify(root)
        self.assertTrue(
            sdt_ok,
            f"Error semántico en línea {sdt_line}: {analyzer.error_message}"
        )

        return CodeGenerator().generate(root)

    def test_enlaza_ejemplo_aritmetico(self):
        ir = self.compile_to_ir(
            "int x = 2 + 3 * 4; printf(x);"
        )
        linked = Linker().link(ir)

        self.assertEqual(linked.instructions[-1].opcode, "HALT")
        self.assertEqual(
            [i.opcode for i in linked.instructions].count("BIN_OP"), 2
        )
        self.assertEqual(len(linked.symbols), 1)

    def test_enlaza_if_while_y_for(self):
        source = """
        int total = 0;
        for (int i = 0; i < 3; i = i + 1) {
            total = total + i;
        }
        while (total < 4) {
            total = total + 1;
        }
        if (total == 4) { printf("ok", total); }
        else { printf("error"); }
        """
        ir = self.compile_to_ir(source)
        linked = Linker().link(ir)

        opcodes = [instruction.opcode for instruction in linked.instructions]
        self.assertNotIn("LABEL", opcodes)
        self.assertIn("ENTER_SCOPE", opcodes)
        self.assertIn("EXIT_SCOPE", opcodes)
        self.assertIn("JMP", opcodes)
        self.assertIn("JMP_FALSE", opcodes)
        for instruction in linked.instructions:
            if instruction.opcode in ("JMP", "JMP_FALSE"):
                self.assertIsInstance(instruction.operands[0], int)

    def test_enlaza_cortocircuito(self):
        source = "bool b = False and (1 / 0 == 0); printf(b);"
        ir = self.compile_to_ir(source)
        linked = Linker().link(ir)
        self.assertTrue(
            any(i.opcode == "JMP_FALSE" for i in linked.instructions)
        )
        self.assertFalse(
            any(i.opcode == "LABEL" for i in linked.instructions)
        )


if __name__ == "__main__":
    unittest.main()
