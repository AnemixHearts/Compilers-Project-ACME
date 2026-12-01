"""Punto de coordinación del compilador ACME.

Coordina el recorrido completo:
Reader -> Lexer -> Parser LL(1) -> SDT -> CodeGenerator -> Linker -> VM.
Las funciones ejecutar_desde_string/ejecutar_desde_archivo se conservan
por compatibilidad con los reportes del analizador léxico de entregas previas.
"""

import argparse
from pathlib import Path

from .io.reader import Reader
from .io.writer import Writer
from .lexer.scanner import Scanner
from .parser.ll1_parser import LL1Parser
from .sdt.analyzer import SDTAnalyzer
from .codegen.generator import CodeGenerator, CodeGenerationError
from .linker.linker import Linker, LinkerError
from .vm.virtual_machine import VirtualMachine


def _empty_result():
    """Crea un resultado con el mismo esquema para todas las etapas."""
    return {
        "status": None,
        "input_error_message": None,
        "tokens": [],
        "lexical_errors": [],
        "symbol_table": [],
        "parse_ok": None,
        "parse_tree": None,
        "syntax_error_line": None,
        "syntax_error_message": None,
        "sdt_ok": None,
        "sdt_error_line": None,
        "sdt_error_message": None,
        "codegen_ok": None,
        "codegen_error_line": None,
        "codegen_error_message": None,
        "ir_program": None,
        "ir_instructions": [],
        "link_ok": None,
        "link_error_line": None,
        "link_error_message": None,
        "linked_program": None,
        "linked_instructions": [],
        "execution_ok": None,
        "execution_output": "",
        "runtime_error_line": None,
        "runtime_error_message": None,
        "execution_steps": 0,
        "trace": [],
        "messages": [],
    }


def _input_error(message):
    result = _empty_result()
    result["status"] = "input_error"
    result["input_error_message"] = message
    result["messages"] = ["Input error...", message]
    return result


def run_compiler(source_code):
    """Ejecuta todas las etapas del compilador ACME sobre una cadena.

    Devuelve un diccionario con los resultados y diagnósticos por etapa.
    Una fase posterior solo se ejecuta cuando la anterior termina bien.
    """
    source = Reader.read_string(source_code)
    result = _empty_result()

    # 1. Lectura y análisis léxico.
    scanner = Scanner(source)
    tokens = scanner.escanear()
    result["tokens"] = tokens
    result["lexical_errors"] = scanner.errores
    result["symbol_table"] = scanner.symbol_table.all_symbols()

    if scanner.errores:
        result["status"] = "lexical_error"
        result["messages"] = ["Lexical error..."]
        return result

    # 2. Análisis sintáctico LL(1).
    parser = LL1Parser()
    parse_ok, parse_tree, syntax_line = parser.parse(tokens)
    result["parse_ok"] = parse_ok
    result["parse_tree"] = parse_tree
    result["syntax_error_line"] = syntax_line
    result["syntax_error_message"] = parser.error_message
    result["trace"] = parser.get_trace()

    if not parse_ok:
        result["status"] = "syntax_error"
        result["messages"] = [
            "Parsing error...",
            f"error in line {syntax_line}",
        ]
        return result

    # 3. Análisis semántico mediante SDT.
    analyzer = SDTAnalyzer(scanner.symbol_table)
    sdt_ok, sdt_line = analyzer.verify(parse_tree)
    result["sdt_ok"] = sdt_ok
    result["sdt_error_line"] = sdt_line
    result["sdt_error_message"] = analyzer.error_message
    result["symbol_table"] = scanner.symbol_table.all_symbols()

    if not sdt_ok:
        result["status"] = "semantic_error"
        result["messages"] = [
            "Parsing Success!",
            "SDT error...",
            f"error in line {sdt_line}",
        ]
        return result

    # Se conservan estos dos mensajes para mantener compatibilidad con
    # las pruebas y clientes de la interfaz de la entrega anterior.
    result["messages"] = ["Parsing Success!", "SDT Verified!"]

    # 4. Generación de código intermedio.
    try:
        ir_program = CodeGenerator().generate(parse_tree)
    except CodeGenerationError as error:
        result["status"] = "codegen_error"
        result["codegen_ok"] = False
        result["codegen_error_line"] = error.line
        result["codegen_error_message"] = str(error)
        result["messages"].append("Code generation error...")
        return result

    result["codegen_ok"] = True
    result["ir_program"] = ir_program
    result["ir_instructions"] = [repr(item) for item in ir_program.instructions]

    # 5. Enlace de etiquetas, símbolos y almacenamiento.
    try:
        linked_program = Linker().link(ir_program)
    except LinkerError as error:
        result["status"] = "link_error"
        result["link_ok"] = False
        result["link_error_line"] = error.line
        result["link_error_message"] = error.message
        result["messages"].append("Link error...")
        return result

    result["link_ok"] = True
    result["linked_program"] = linked_program
    result["linked_instructions"] = [
        repr(item) for item in linked_program.instructions
    ]

    # 6. Ejecución en la máquina virtual.
    execution = VirtualMachine().execute(linked_program)
    result["execution_ok"] = execution.success
    result["execution_output"] = execution.output
    result["runtime_error_line"] = execution.error_line
    result["runtime_error_message"] = execution.error_message
    result["execution_steps"] = execution.steps

    if not execution.success:
        result["status"] = "runtime_error"
        result["messages"].append("Runtime error...")
        return result

    result["status"] = "success"
    return result


def run_compiler_from_file(file_path):
    """Lee un archivo UTF-8 y ejecuta el compilador completo."""
    try:
        source_code = Reader.read_file(file_path)
    except FileNotFoundError:
        return _input_error(
            f"No se encontró el archivo '{file_path}'."
        )
    except UnicodeDecodeError as error:
        return _input_error(
            f"El archivo '{file_path}' no contiene texto UTF-8 válido: {error}."
        )
    except OSError as error:
        return _input_error(
            f"No se pudo leer el archivo '{file_path}': {error}."
        )

    result = run_compiler(source_code)
    result["input_file"] = str(file_path)
    return result


def ejecutar_desde_string(codigo, salida=None):
    """Ejecuta únicamente el Lexer y conserva el reporte histórico."""
    fuente = Reader.read_string(codigo)
    scanner = Scanner(fuente)
    tokens = scanner.escanear()
    Writer().escribir(tokens, scanner.errores, salida)
    return scanner


def ejecutar_desde_archivo(ruta_entrada, salida=None):
    """Ejecuta únicamente el Lexer y conserva el reporte histórico."""
    fuente = Reader.read_file(ruta_entrada)
    scanner = Scanner(fuente)
    tokens = scanner.escanear()
    Writer().escribir(tokens, scanner.errores, salida)
    return scanner


def construir_parser():
    """Construye los argumentos de consola de ACME."""
    parser = argparse.ArgumentParser(
        description="Compilador ACME: Lexer, Parser, SDT, IR, Linker y VM."
    )
    entrada = parser.add_mutually_exclusive_group()
    entrada.add_argument(
        "-s", "--string", dest="codigo",
        help="Código fuente escrito directamente como cadena."
    )
    entrada.add_argument(
        "-f", "--file", dest="archivo",
        help="Ruta del archivo de código fuente UTF-8."
    )
    parser.add_argument(
        "-o", "--output", dest="salida", default=None,
        help="Ruta opcional para guardar el reporte de ejecución."
    )
    return parser


def _format_compiler_result(result):
    """Convierte el resultado estructurado en un reporte para la consola."""
    lines = ["- ACME COMPILER -"]
    status = result.get("status")

    if status == "input_error":
        message = result["input_error_message"]
        if message.startswith("No se encontró el archivo"):
            lines.append(f"Error: {message[0].lower() + message[1:]}")
        else:
            lines.append(f"Input error: {message}")
        return "\n".join(lines) + "\n"

    if status == "lexical_error":
        lines.append("Lexical error...")
        for error in result["lexical_errors"]:
            lines.append(
                f"Línea {error.get('linea', '?')}, "
                f"columna {error.get('columna', '?')}: "
                f"{error.get('mensaje', 'Error léxico')}"
            )
        return "\n".join(lines) + "\n"

    if status == "syntax_error":
        lines.append("Parsing error...")
        lines.append(f"Línea {result['syntax_error_line']}: "
                     f"{result['syntax_error_message']}")
        return "\n".join(lines) + "\n"

    if status == "semantic_error":
        lines.extend([
            "Parsing Success!",
            "SDT error...",
            f"Línea {result['sdt_error_line']}: {result['sdt_error_message']}",
        ])
        return "\n".join(lines) + "\n"

    lines.extend(["Parsing Success!", "SDT Verified!"])

    if status == "codegen_error":
        lines.extend([
            "Code generation error...",
            f"Línea {result['codegen_error_line']}: "
            f"{result['codegen_error_message']}",
        ])
    elif status == "link_error":
        lines.extend([
            "Code generation completed.",
            "Link error...",
            f"Línea {result['link_error_line']}: "
            f"{result['link_error_message']}",
        ])
    else:
        lines.extend(["Linker Verified!", f"Instrucciones ejecutadas: {result['execution_steps']}"])
        if status == "runtime_error":
            lines.extend([
                "Runtime error...",
                f"Línea {result['runtime_error_line']}: "
                f"{result['runtime_error_message']}",
            ])

        if result.get("execution_output"):
            lines.append("--- Salida del programa ---")
            lines.append(result["execution_output"].rstrip("\n"))
        elif status == "success":
            lines.append("Ejecución finalizada sin salida de printf.")

    return "\n".join(lines) + "\n"


def _write_report(report, output_path):
    """Guarda el reporte de consola en UTF-8."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report, encoding="utf-8")


def main():
    """Punto de entrada CLI; -f y -s ejecutan el compilador completo."""
    parser = construir_parser()
    args = parser.parse_args()

    if args.codigo is not None:
        result = run_compiler(args.codigo)
        report = _format_compiler_result(result)
        print(report, end="")
        if args.salida:
            _write_report(report, args.salida)
        return

    if args.archivo is not None:
        result = run_compiler_from_file(args.archivo)
        report = _format_compiler_result(result)
        print(report, end="")
        if args.salida:
            _write_report(report, args.salida)
        return

    # Se conserva el ejemplo léxico sin argumentos por compatibilidad con
    # la demostración de la primera entrega. La entrega final usa -f.
    ejemplo = 'printf("This is an example"); int a = 10;'
    print("No se especificó una entrada.")
    print("Ejecutando el ejemplo del PDF:")
    ejecutar_desde_string(ejemplo, args.salida)


if __name__ == "__main__":
    main()
