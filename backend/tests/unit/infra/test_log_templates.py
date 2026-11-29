import ast
from pathlib import Path

import luml

LOG_LEVEL_METHODS = frozenset(
    {"debug", "info", "warning", "error", "exception", "critical", "log"}
)


def receiver_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return receiver_name(node.func)
    return ""


def message_argument(call: ast.Call, position: int) -> ast.expr | None:
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == "msg"), None)


def non_constant_names(source: str) -> list[int]:
    violations = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr in LOG_LEVEL_METHODS
            and "log" in receiver_name(func.value).lower()
        ):
            argument = message_argument(node, 1 if func.attr == "log" else 0)
        elif receiver_name(func) == "traced":
            argument = message_argument(node, 0)
        else:
            continue
        if not (isinstance(argument, ast.Constant) and isinstance(argument.value, str)):
            violations.append(node.lineno)
    return violations


def test_log_templates_and_span_names_are_string_literals() -> None:
    package = Path(luml.__file__).parent
    violations = [
        f"{path.relative_to(package)}:{line}"
        for path in sorted(package.rglob("*.py"))
        for line in non_constant_names(path.read_text())
    ]
    assert violations == []


def test_guard_detects_dynamic_messages() -> None:
    source = "\n".join(
        [
            'logger.info("fixed %s", value)',
            'logging.getLogger(__name__).warning(f"user {name}")',
            "self._logger.error(message)",
            'logger.log(logging.INFO, "fixed")',
            "audit_logger.log(logging.INFO, text)",
            'traced("email send")',
            "traced(name)",
            "results.info(value)",
        ]
    )
    assert non_constant_names(source) == [2, 3, 5, 7]
