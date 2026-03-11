"""
generate_config.py — Auto-writes Claude Desktop MCP config
Usage: python generate_config.py [--write] [--show]
"""
import sys, os, json
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.absolute()
PYTHON_EXE   = sys.executable

CONFIG = {
    "mcpServers": {
        "indiaquant": {
            "command": str(PYTHON_EXE),
            "args":    [str(PROJECT_ROOT / "server.py")],
            "env": {
                "PYTHONPATH":       str(PROJECT_ROOT),
                "PYTHONUNBUFFERED": "1",
                "NEWSAPI_KEY":      "",
                "ALPHAVANTAGE_KEY": ""
            }
        }
    }
}

if "--write" in sys.argv:
    if sys.platform == "win32":
        cfg_dir = Path(os.environ["APPDATA"]) / "Claude"
    elif sys.platform == "darwin":
        cfg_dir = Path.home() / "Library" / "Application Support" / "Claude"
    else:
        cfg_dir = Path.home() / ".config" / "Claude"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "claude_desktop_config.json"
    cfg_path.write_text(json.dumps(CONFIG, indent=2))
    print(f"Config written to: {cfg_path}")
    print(f"Python: {PYTHON_EXE}")
    print(f"Server: {PROJECT_ROOT / 'server.py'}")
else:
    print(json.dumps(CONFIG, indent=2))
    print("\nRun with --write to save to Claude Desktop config directory.")
