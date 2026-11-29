"""Pruebas de integración del coordinador completo de ACME."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ..main import run_compiler, run_compiler_from_file


class TestCompilerExecution(unittest.TestCase):

    def test_arithmetic_and_output(self):
        result = run_compiler("int x = 2 + 3 * 4; printf(x);")
        self.assertEqual(result["status"], "success")
        self.assertTrue(result["codegen_ok"])
        self.assertTrue(result["link_ok"])
        self.assertTrue(result["execution_ok"])
        self.assertEqual(result["execution_output"], "14\n")

    def test_design_acceptance_a1(self):
        source = '''
int total = 0;
for (int i = 0; i < 3; i = i + 1) {
    total = total + i;
}
if (total == 3) { printf("Total", total); }
else { printf("Error"); }
'''
        result = run_compiler(source)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["execution_output"], "Total 3\n")

    def test_runtime_error_keeps_previous_output(self):
        result = run_compiler('printf("antes"); int x = 1 / 0;')
        self.assertEqual(result["status"], "runtime_error")
        self.assertFalse(result["execution_ok"])
        self.assertEqual(result["execution_output"], "antes\n")
        self.assertIn("División entre cero", result["runtime_error_message"])

    def test_input_file(self):
        with TemporaryDirectory() as directory:
            source_path = Path(directory) / "programa.acme"
            source_path.write_text('printf("hola");', encoding="utf-8")
            result = run_compiler_from_file(source_path)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["execution_output"], "hola\n")

    def test_missing_input_file_returns_diagnostic(self):
        result = run_compiler_from_file("archivo_inexistente_acme.src")
        self.assertEqual(result["status"], "input_error")
        self.assertIn("No se encontró", result["input_error_message"])


if __name__ == "__main__":
    unittest.main()
