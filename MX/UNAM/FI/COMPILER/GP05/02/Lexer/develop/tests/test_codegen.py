import unittest

from ..lexer.scanner import Scanner
from ..parser.ll1_parser import LL1Parser
from ..sdt.analyzer import SDTAnalyzer
from ..codegen.generator import CodeGenerator, CodeGenerationError


class TestCodeGenerator(unittest.TestCase):

    def compile_to_ir(self, source):
        scanner = Scanner(source)
        tokens = scanner.escanear()
        self.assertEqual(scanner.errores, [])

        parser = LL1Parser()
        parse_ok, root, line = parser.parse(tokens)
        self.assertTrue(parse_ok, parser.error_message)

        analyzer = SDTAnalyzer(scanner.symbol_table)
        sdt_ok, line = analyzer.verify(root)
        self.assertTrue(sdt_ok, analyzer.error_message)

        return CodeGenerator().generate(root)

    def opcodes(self, program):
        return [instruction.opcode for instruction in program.instructions]

    def test_expression_precedence_and_printf(self):
        program = self.compile_to_ir("int x = 2 + 3 * 4; printf(x);")
        self.assertEqual(
            self.opcodes(program),
            ["PUSH_CONST", "PUSH_CONST", "PUSH_CONST", "BIN_OP", "BIN_OP",
             "STORE", "LOAD", "PRINT", "HALT"]
        )
        self.assertEqual([c.value for c in program.constants], [2, 3, 4])
        self.assertEqual(program.instructions[3].operands[0], "*")
        self.assertEqual(program.instructions[4].operands[0], "+")
        self.assertEqual(program.instructions[5].operands, ("S0",))
        self.assertEqual(program.instructions[7].operands, (1,))
        self.assertEqual(program.symbols["S0"].name, "x")

    def test_assignment_and_printf_multiple_arguments(self):
        program = self.compile_to_ir('int x = 1; x = x + 2; printf("valor", x, True);')
        self.assertEqual(program.instructions[-2].opcode, "PRINT")
        self.assertEqual(program.instructions[-2].operands, (3,))
        self.assertEqual(program.instructions[-1].opcode, "HALT")
        self.assertEqual(len(program.symbols), 1)

    def test_unary_negative(self):
        program = self.compile_to_ir("int x = -5;")
        self.assertEqual(self.opcodes(program), ["PUSH_CONST", "UNARY_NEG", "STORE", "HALT"])

    def test_unary_not(self):
        program = self.compile_to_ir("bool x = not False;")
        self.assertEqual(self.opcodes(program), ["PUSH_CONST", "UNARY_NOT", "STORE", "HALT"])

    def test_reuses_typed_constants(self):
        program = self.compile_to_ir("int x = 5; int y = 5;")
        self.assertEqual(len(program.constants), 1)
        self.assertEqual(program.instructions[0].operands, (0,))
        self.assertEqual(program.instructions[2].operands, (0,))

    def test_distinct_symbol_references_get_distinct_ids(self):
        program = self.compile_to_ir("int x = 1; int y = 2; printf(x, y);")
        self.assertEqual(set(program.symbols), {"S0", "S1"})
        self.assertEqual(program.symbols["S0"].name, "x")
        self.assertEqual(program.symbols["S1"].name, "y")

    def test_if_without_else(self):
        program = self.compile_to_ir('if (True) { printf("yes"); }')
        ops = self.opcodes(program)
        self.assertIn("JMP_FALSE", ops)
        self.assertEqual(ops.count("ENTER_SCOPE"), 1)
        self.assertEqual(ops.count("EXIT_SCOPE"), 1)
        self.assertEqual(ops.count("LABEL"), 1)
        self.assertEqual(ops[-1], "HALT")

    def test_if_else(self):
        program = self.compile_to_ir('if (True) { printf("yes"); } else { printf("no"); }')
        ops = self.opcodes(program)
        self.assertIn("JMP_FALSE", ops)
        self.assertEqual(ops.count("ENTER_SCOPE"), 2)
        self.assertEqual(ops.count("EXIT_SCOPE"), 2)
        self.assertEqual(ops.count("JMP"), 1)
        self.assertEqual(ops.count("LABEL"), 2)

    def test_while(self):
        program = self.compile_to_ir("int i = 0; while (i < 3) { i = i + 1; }")
        ops = self.opcodes(program)
        self.assertEqual(ops.count("LABEL"), 2)
        self.assertEqual(ops.count("JMP_FALSE"), 1)
        self.assertEqual(ops.count("JMP"), 1)
        self.assertEqual(ops.count("ENTER_SCOPE"), 1)
        self.assertEqual(ops.count("EXIT_SCOPE"), 1)

    def test_for(self):
        program = self.compile_to_ir("for (int i = 0; i < 3; i = i + 1) { printf(i); }")
        ops = self.opcodes(program)
        self.assertEqual(ops.count("LABEL"), 2)
        self.assertEqual(ops.count("JMP_FALSE"), 1)
        self.assertEqual(ops.count("JMP"), 1)
        self.assertEqual(ops.count("ENTER_SCOPE"), 2)
        self.assertEqual(ops.count("EXIT_SCOPE"), 2)
        self.assertIsNotNone(program.symbol_scopes["S0"])

    def test_and_short_circuit(self):
        program = self.compile_to_ir("bool b = True and False;")
        ops = self.opcodes(program)
        self.assertEqual(ops.count("JMP_FALSE"), 1)
        self.assertIn(False, [c.value for c in program.constants])
        self.assertIn("LABEL", ops)

    def test_or_short_circuit(self):
        program = self.compile_to_ir("bool b = False or True;")
        ops = self.opcodes(program)
        self.assertEqual(ops.count("JMP_FALSE"), 1)
        self.assertIn(True, [c.value for c in program.constants])
        self.assertIn("LABEL", ops)

    def test_short_circuit_skips_division_right_side(self):
        program = self.compile_to_ir("bool b = False and (1 / 0 == 0);")
        ops = self.opcodes(program)
        jump_index = ops.index("JMP_FALSE")
        divide_index = next(
            index for index, instruction in enumerate(program.instructions)
            if instruction.opcode == "BIN_OP" and instruction.operands[0] == "/"
        )
        self.assertLess(jump_index, divide_index)

    def test_nested_scope_metadata(self):
        program = self.compile_to_ir(
            'int outside = 1; if (True) { int inside = 2; printf(outside, inside); }'
        )
        ids_by_name = {symbol.name: symbol_id for symbol_id, symbol in program.symbols.items()}
        self.assertIsNone(program.symbol_scopes[ids_by_name["outside"]])
        self.assertIsNotNone(program.symbol_scopes[ids_by_name["inside"]])
        scope_id = program.symbol_scopes[ids_by_name["inside"]]
        self.assertIn(scope_id, program.scope_parents)

    def test_rejects_identifier_without_symbol_reference(self):
        scanner = Scanner("int x = 1;")
        tokens = scanner.escanear()
        parser = LL1Parser()
        ok, root, _ = parser.parse(tokens)
        self.assertTrue(ok)
        with self.assertRaises(CodeGenerationError):
            CodeGenerator().generate(root)


if __name__ == "__main__":
    unittest.main()
