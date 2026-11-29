import unittest

from ..lexer.scanner import Scanner
from ..parser.ll1_parser import LL1Parser
from ..sdt.analyzer import SDTAnalyzer
from ..codegen.generator import CodeGenerator
from ..linker.linker import Linker
from ..vm.virtual_machine import VirtualMachine


class TestVirtualMachine(unittest.TestCase):

    def execute_source(self, source, max_steps=100000):
        scanner = Scanner(source)
        tokens = scanner.escanear()
        self.assertEqual(scanner.errores, [], "La entrada tiene errores léxicos.")

        parser = LL1Parser()
        parse_ok, root, syntax_line = parser.parse(tokens)
        self.assertTrue(
            parse_ok,
            f"Error sintáctico en línea {syntax_line}: {parser.error_message}",
        )

        analyzer = SDTAnalyzer(scanner.symbol_table)
        sdt_ok, sdt_line = analyzer.verify(root)
        self.assertTrue(
            sdt_ok,
            f"Error semántico en línea {sdt_line}: {analyzer.error_message}",
        )

        ir = CodeGenerator().generate(root)
        linked = Linker().link(ir)
        return VirtualMachine(max_steps=max_steps).execute(linked)

    def test_arithmetic_precedence_and_printf(self):
        result = self.execute_source("int x = 2 + 3 * 4; printf(x);")
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "14\n")

    def test_empty_output_program(self):
        result = self.execute_source("int x = 10;")
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "")

    def test_printf_multiple_arguments_and_bool(self):
        result = self.execute_source('printf("ACME", 12, True, False);')
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "ACME 12 True False\n")

    def test_if_then_branch(self):
        source = 'if (True) { printf("yes"); } else { printf("no"); }'
        result = self.execute_source(source)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "yes\n")

    def test_if_else_branch(self):
        source = 'if (False) { printf("yes"); } else { printf("no"); }'
        result = self.execute_source(source)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "no\n")

    def test_while_loop(self):
        source = "int i = 0; while (i < 3) { printf(i); i = i + 1; }"
        result = self.execute_source(source)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "0\n1\n2\n")

    def test_for_loop(self):
        source = "for (int i = 0; i < 3; i = i + 1) { printf(i); }"
        result = self.execute_source(source)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "0\n1\n2\n")

    def test_design_acceptance_a1(self):
        source = '''
int total = 0;
for (int i = 0; i < 3; i = i + 1) {
    total = total + i;
}
if (total == 3) { printf("Total", total); }
else { printf("Error"); }
'''
        result = self.execute_source(source)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "Total 3\n")

    def test_and_short_circuit(self):
        result = self.execute_source("printf(False and (1 / 0 == 0));")
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "False\n")

    def test_or_short_circuit(self):
        result = self.execute_source("printf(True or (1 / 0 == 0));")
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "True\n")

    def test_division_by_zero(self):
        result = self.execute_source("int x = 1 / 0;")
        self.assertFalse(result.success)
        self.assertIn("División entre cero", result.error_message)
        self.assertEqual(result.error_line, 1)

    def test_uninitialized_variable(self):
        result = self.execute_source("int x; printf(x);")
        self.assertFalse(result.success)
        self.assertIn("sin inicializar", result.error_message)
        self.assertEqual(result.error_line, 1)

    def test_integer_division_truncates_toward_zero(self):
        result = self.execute_source("int x = -7 / 2; printf(x);")
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "-3\n")

    def test_integer_overflow(self):
        result = self.execute_source("int x = 2147483647 + 1;")
        self.assertFalse(result.success)
        self.assertIn("Desbordamiento de entero de 32 bits", result.error_message)

    def test_minimum_signed_integer_literal(self):
        result = self.execute_source("printf(-2147483648);")
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "-2147483648\n")

    def test_negating_minimum_integer_variable_overflows(self):
        result = self.execute_source("int x = -2147483648; x = -x;")
        self.assertFalse(result.success)
        self.assertIn("Desbordamiento de entero de 32 bits", result.error_message)
        self.assertEqual(result.error_line, 1)

    def test_local_frame_reinitialized_each_while_iteration(self):
        source = '''
int i = 0;
while (i < 2) {
    int x;
    if (i == 0) { x = 7; }
    printf(x);
    i = i + 1;
}
'''
        result = self.execute_source(source)
        self.assertFalse(result.success)
        self.assertEqual(result.output, "7\n")
        self.assertIn("sin inicializar", result.error_message)

    def test_output_is_preserved_on_later_runtime_error(self):
        result = self.execute_source('printf("antes"); int x = 1 / 0;')
        self.assertFalse(result.success)
        self.assertEqual(result.output, "antes\n")

    def test_utf8_string_is_preserved(self):
        source = 'string s = "áéíóú0123456789"; printf(s);'
        result = self.execute_source(source)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(result.output, "áéíóú0123456789\n")

    def test_execution_state_is_reset_between_runs(self):
        source = 'int x = 4; printf(x);'
        scanner = Scanner(source)
        tokens = scanner.escanear()
        parser = LL1Parser()
        ok, root, _ = parser.parse(tokens)
        self.assertTrue(ok)
        analyzer = SDTAnalyzer(scanner.symbol_table)
        ok, _ = analyzer.verify(root)
        self.assertTrue(ok, analyzer.error_message)
        linked = Linker().link(CodeGenerator().generate(root))

        vm = VirtualMachine()
        first = vm.execute(linked)
        second = vm.execute(linked)
        self.assertEqual(first.output, "4\n")
        self.assertEqual(second.output, "4\n")

    def test_instruction_limit_stops_infinite_loop(self):
        result = self.execute_source("while (True) { }", max_steps=30)
        self.assertFalse(result.success)
        self.assertIn("límite", result.error_message)


if __name__ == "__main__":
    unittest.main()
