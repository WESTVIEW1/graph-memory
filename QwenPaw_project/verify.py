# -*- coding: utf-8 -*-
"""Final verification that graph memory config is properly integrated."""
import json
import sys
import os

# 1. Verify JSON files
print("=== 1. JSON Files ===")
for path in [
    os.path.expandvars(r"%USERPROFILE%\.qwenpaw\config.json"),
    os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\agent.json"),
]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        print(f"OK: {path}")
    except Exception as e:
        print(f"BAD: {path}: {e}")

# 2. Verify agent.json has graph_memory_config in running section
agent_path = os.path.expandvars(
    r"%USERPROFILE%\.qwenpaw\workspaces\default\agent.json"
)
with open(agent_path, encoding="utf-8") as f:
    agent = json.load(f)
running = agent.get("running", {})
gmc = running.get("graph_memory_config")
print(f"\n=== 2. agent.json graph_memory_config ===")
print(f"present: {gmc is not None}")
if gmc:
    print(f"  enabled: {gmc.get('enabled')}")
    print(f"  debug_mode: {gmc.get('debug_mode')}")
    print(f"  sqlite_db_path: {gmc.get('sqlite_db_path')}")
    print(f"  has api_key: {bool(gmc.get('llm_api_key'))}")
    print(f"  model: {gmc.get('llm_model')}")

# 3. Pydantic model check
print(f"\n=== 3. Pydantic Model ===")
sys.path = [p for p in sys.path if "QwenPaw" not in p and "GraphMemory" not in p]

try:
    from qwenpaw.config.config import AgentsRunningConfig
    has_field = "graph_memory_config" in AgentsRunningConfig.model_fields
    print(f"graph_memory_config in model: {has_field}")
    if has_field:
        ft = AgentsRunningConfig.model_fields["graph_memory_config"]
        print(f"  type: {ft.annotation}")
except Exception as e:
    print(f"FAIL config import: {e}")

# 4. Full import chain
print(f"\n=== 4. Import Chain ===")
try:
    from qwenpaw.agents.memory.graph_memory_manager import GraphMemoryManager
    print("OK: GraphMemoryManager imported")
    print(f"  has _cfg_get: {hasattr(GraphMemoryManager, '_cfg_get')}")

    # Test _cfg_get
    d = {"enabled": True, "llm_api_key": "sk-test123", "debug_mode": True}
    assert GraphMemoryManager._cfg_get(d, "enabled", False) == True
    assert GraphMemoryManager._cfg_get(d, "llm_api_key", "") == "sk-test123"
    assert GraphMemoryManager._cfg_get(d, "missing_key", "fallback") == "fallback"
    print("  _cfg_get tests PASSED")
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"FAIL: {e}")

# 5. Verify GraphMemoryConfig defaults
print(f"\n=== 5. GraphMemoryConfig Defaults ===")
try:
    from qwenpaw.agents.memory.pcmg_lite.config import GraphMemoryConfig
    cfg = GraphMemoryConfig()
    print(f"  default enabled: {cfg.enabled}")
    print(f"  default sqlite_db_path: '{cfg.sqlite_db_path}'")
    print(f"  default llm_model: {cfg.llm_model}")
except Exception as e:
    print(f"FAIL: {e}")

print("\n=== ALL CHECKS DONE ===")
