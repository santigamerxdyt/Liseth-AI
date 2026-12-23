"""Print a dependency and tool inventory without importing Liseth or reading user data."""
import ast
import importlib.metadata as metadata
import importlib.util
import json
import platform
import os
import re
import sys
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LAYERS = ("actions", "services", "routers", "connectors", "core", "autonomous")


def main():
    print("# Dependencias y herramientas de Liseth\n")
    print(f"Inventario estático con Python {platform.python_version()}. Una declaración no acredita ejecución.\n")
    print("| Distribución de Python | Requisito | Versión en este intérprete |\n|---|---|---|")
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        distribution = re.match(r"[\w.-]+", line).group()
        try:
            version = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            version = "Ausente"
        print(f"| {distribution} | `{line}` | {version} |")
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    print("\n## Node\n")
    for group in ("dependencies", "optionalDependencies"):
        for name, requirement in package.get(group, {}).items():
            installed = Path(os.getenv("LISETH_NODE_MODULES") or ROOT / "node_modules") / name / "package.json"
            version = json.loads(installed.read_text(encoding="utf-8"))["version"] if installed.is_file() else "Ausente"
            print(f"- `{name}` {requirement} · {group} · {version}")

    edges = defaultdict(set)
    imports = defaultdict(set)
    missing_internal = defaultdict(set)
    print("\n## Módulos e interfaces\n")
    for layer in LAYERS:
        files = sorted(p for p in (ROOT / "app" / layer).glob("*.py") if p.stem != "__init__")
        print(f"\n### {layer} ({len(files)})\n")
        for file in files:
            tree = ast.parse(file.read_text(encoding="utf-8-sig"))
            routes = []
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    modules.append(node.module)
                    if node.module == "core" and not node.level:
                        for alias in node.names:
                            module = ROOT / "core" / alias.name
                            if not module.with_suffix(".py").is_file() and not module.is_dir():
                                missing_internal[alias.name].add(file.stem)
                elif isinstance(node, ast.Import):
                    modules.extend(alias.name for alias in node.names)
                for module in modules:
                    parts = module.split(".")
                    if parts[0] == "app" and len(parts) > 1:
                        edges[layer].add(parts[1])
                    elif parts[0] not in sys.stdlib_module_names:
                        imports[layer].add(parts[0])
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    if node.func.value.id == "router" and node.args and isinstance(node.args[0], ast.Constant):
                        routes.append(f"`{node.func.attr.upper()} {node.args[0].value}`")
            detail = " · " + ", ".join(routes) if routes else ""
            print(f"- `{file.stem}`{detail}")
    print("\n## Dependencias entre capas\n\n| Capa | Módulos de app importados | Otros imports fuera de la biblioteca estándar |\n|---|---|---|")
    for layer in LAYERS:
        print(f"| {layer} | {', '.join(sorted(edges[layer]))} | {', '.join(sorted(imports[layer]))} |")
    print("\n## Nombres importados sin módulo visible para el ejecutor del inventario\n")
    roots = sorted(set().union(*imports.values()) - {"app", "core"})
    missing = [name for name in roots if importlib.util.find_spec(name) is None]
    print(", ".join(f"`{name}`" for name in missing) or "Todas visibles.")
    print("\nLa lista puede incluir nombres internos de entradas antiguas y ramas opcionales. Se comprobó la resolución de nombres sin invocar las acciones.")
    print("\n## Referencias a core sin archivo de módulo en la raíz\n")
    for name, users in sorted(missing_internal.items()):
        print(f"- `core.{name}` aparece en " + ", ".join(sorted(users)))
    tree = ast.parse((ROOT / "app/services/action_dispatcher.py").read_text(encoding="utf-8"))
    decl = next(n for n in tree.body if isinstance(n, ast.AnnAssign) and n.target.id == "SYSTEM_TOOL_DECLARATIONS")
    names = sorted(d["name"] for d in ast.literal_eval(decl.value))
    print(f"\n## Herramientas declaradas al modelo ({len(names)})\n\n" + ", ".join(f"`{n}`" for n in names))
    for name in ("skills", ".agents/skills", "tools", "scripts", "lib"):
        pattern = "*/SKILL.md" if "skills" in name else ("**/*.js" if name == "lib" else "*")
        paths = sorted(path for path in (ROOT / name).glob(pattern) if path.is_file())
        print(f"\n## {name} ({len(paths)})\n\n" + ", ".join(f"`{p.relative_to(ROOT / name).as_posix()}`" for p in paths))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
