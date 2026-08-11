import ast
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent
MAIN = ROOT / "main.py"
CONTRACT = ROOT / "contracts" / "mcp-interface-v1.json"


def registered_tool_signatures() -> dict[str, list[str]]:
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    signatures: dict[str, list[str]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        registered = any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "mcp"
            and decorator.func.attr == "tool"
            for decorator in node.decorator_list
        )
        if registered:
            signatures[node.name] = [argument.arg for argument in node.args.args]
    return signatures


class InterfaceContractTests(unittest.TestCase):
    def test_registered_tools_match_the_canonical_interface(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        expected = {item["name"] for item in contract["tools"]}
        self.assertEqual(set(registered_tool_signatures()), expected)

    def test_submit_alpha_requires_per_alpha_user_confirmation(self):
        signatures = registered_tool_signatures()
        self.assertIn("submit_alpha", signatures)
        self.assertEqual(signatures["submit_alpha"], ["alpha_id", "user_confirmation"])

    def test_submit_alpha_checks_approval_before_platform_access(self):
        source = MAIN.read_text(encoding="utf-8")
        tree = ast.parse(source)
        submit = next(
            node
            for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "submit_alpha"
        )
        function_source = ast.get_source_segment(source, submit)
        approval_position = function_source.index("validate_submission_approval")
        platform_position = function_source.index("brain_client.get_alpha_details")
        self.assertLess(approval_position, platform_position)

    def test_repository_has_no_local_project_coupling(self):
        forbidden = (
            "AI_" + "worker",
            "AI_" + "for_WQB",
            "wqb-" + "share-03",
            "F:" + "\\WorldQuantBrain",
            "C:" + "\\Users",
            "lavender" + "1203/world-quant-brain-mcp",
        )
        violations = []
        ignored_parts = {
            ".git",
            ".venv",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
        }
        for path in ROOT.rglob("*"):
            if not path.is_file() or any(part in ignored_parts for part in path.parts):
                continue
            if path.suffix.lower() not in {
                ".py", ".md", ".json", ".toml", ".yml", ".yaml", ".txt", ".service", ".conf"
            }:
                continue
            relative = path.relative_to(ROOT)
            text = path.read_text(encoding="utf-8", errors="ignore")
            for token in forbidden:
                if token.lower() in text.lower():
                    violations.append(f"{relative}: {token}")
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
