import ast
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class DeploymentPortabilityTests(unittest.TestCase):
    def test_all_python_imports_are_local_stdlib_or_declared_runtime_dependencies(self):
        local_modules = {
            path.stem for path in ROOT.glob("*.py")
        } | {path.name for path in ROOT.iterdir() if path.is_dir()}
        declared_dependencies = {
            # Available only inside the BRAIN Labs runtime used by emitted scripts.
            "brain",
            "bs4",
            "dotenv",
            "email_validator",
            "mcp",
            "msgpack",
            "numpy",
            "pandas",
            "playwright",
            "pydantic",
            "redis",
            "requests",
            "starlette",
        }
        allowed = set(sys.stdlib_module_names) | local_modules | declared_dependencies
        unresolved = []

        for path in ROOT.rglob("*.py"):
            if any(part in {".git", ".venv", "__pycache__"} for part in path.parts):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [alias.name.split(".", 1)[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    roots = [node.module.split(".", 1)[0]]
                else:
                    continue
                for imported_root in roots:
                    if imported_root not in allowed:
                        unresolved.append(f"{path.relative_to(ROOT)}: {imported_root}")

        self.assertEqual(unresolved, [])

    def test_docker_context_excludes_secrets_and_local_build_artifacts(self):
        dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
        entries = {
            line.strip()
            for line in dockerignore.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        self.assertTrue({".env", ".git", ".venv", "__pycache__"}.issubset(entries))

    def test_compose_uses_immutable_image_code_and_a_dedicated_data_volume(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertNotIn("./:/app", compose)
        self.assertNotIn("/app/config:rw", compose)
        self.assertIn("mcp_data:/data", compose)
        self.assertIn("MCP_CONFIG_FILE: /data/user_config.json", compose)
        self.assertIn("CANDIDATE_POOL_FILE: /data/candidate_pool.json", compose)

    def test_deployment_templates_do_not_require_a_fixed_checkout_path(self):
        unit_template = ROOT / "deploy" / "systemd" / "mcp-http.service.template"
        installer = ROOT / "deploy" / "systemd" / "install.sh"
        self.assertTrue(unit_template.is_file())
        self.assertTrue(installer.is_file())
        self.assertIn("@@INSTALL_DIR@@", unit_template.read_text(encoding="utf-8"))

    def test_nginx_targets_the_host_port_exposed_by_compose(self):
        nginx = (ROOT / "deploy" / "nginx" / "mcp_http.conf").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1:8876", nginx)
        self.assertNotIn("127.0.0.1:8000", nginx)

    def test_labs_script_is_standalone_when_emitted(self):
        source = (ROOT / "labs_data_analysis_agent.py").read_text(encoding="utf-8")
        self.assertNotIn("from scripts.python_alpha_policy import", source)
        compile(source, "labs_data_analysis_agent.py", "exec")

    def test_compose_configuration_is_valid_when_docker_is_available(self):
        result = subprocess.run(
            ["docker", "compose", "config", "--quiet"],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
