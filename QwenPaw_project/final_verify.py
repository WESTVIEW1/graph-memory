# -*- coding: utf-8 -*-
"""最终端到端验证：配置 → 模型 → 选择后端 → 启动"""
import sys, json, asyncio, os

print('='*60)
print('FINAL END-TO-END VERIFICATION')
print('='*60)

# 1. agent.json 校验
agent_path = os.path.expandvars(r'%USERPROFILE%\.qwenpaw\workspaces\default\agent.json')
with open(agent_path, encoding='utf-8') as f:
    agent = json.load(f)
running = agent.get('running', {})
backend = running.get('memory_manager_backend')
gmc = running.get('graph_memory_config')
print(f'[1] agent.json: backend={backend}, graph_memory_config={gmc is not None}')
assert backend == 'pcmg_graph', f'FAIL: backend is {backend}'
assert gmc and gmc.get('enabled'), f'FAIL: enabled is {gmc.get("enabled") if gmc else "N/A"}'
print('    PASS')

# 2. config.json 校验
cfg_path = os.path.expandvars(r'%USERPROFILE%\.qwenpaw\config.json')
with open(cfg_path, encoding='utf-8') as f:
    cfg = json.load(f)
running2 = cfg.get('agents', {}).get('running', {})
backend2 = running2.get('memory_manager_backend')
gmc2 = running2.get('graph_memory_config')
print(f'[2] config.json: backend={backend2}, graph_memory_config={gmc2 is not None}')
assert backend2 == 'pcmg_graph', f'FAIL: backend is {backend2}'
assert gmc2 and gmc2.get('enabled'), f'FAIL: enabled is {gmc2.get("enabled") if gmc2 else "N/A"}'
print('    PASS')

# 3. Pydantic model 校验
sys.path = [p for p in sys.path if 'QwenPaw' not in p and 'GraphMemory' not in p]
from qwenpaw.config.config import AgentsRunningConfig, load_agent_config
has_field = 'graph_memory_config' in AgentsRunningConfig.model_fields
print(f'[3] Pydantic model has graph_memory_config: {has_field}')
assert has_field, 'FAIL: model missing field'
print('    PASS')

# 4. Config 加载校验
cfg_obj = load_agent_config('default')
raw_cfg = getattr(cfg_obj.running, 'graph_memory_config', None)
print(f'[4] load_agent_config: raw_cfg type={type(raw_cfg).__name__}, enabled={raw_cfg.get("enabled") if raw_cfg else "NONE"}')
assert raw_cfg and raw_cfg.get('enabled'), 'FAIL: config not loaded'
print('    PASS')

# 5. Backend registry 校验
from qwenpaw.agents.memory.base_memory_manager import get_memory_manager_backend, memory_registry
backends = memory_registry.list_registered()
cls = get_memory_manager_backend('pcmg_graph')
print(f'[5] Registry: backends={backends}, pcmg_graph class={cls.__name__ if cls else "NONE"}')
assert cls is not None, 'FAIL: backend not registered'
print('    PASS')

# 6. GraphMemoryManager 启动校验
from qwenpaw.agents.memory.graph_memory_manager import GraphMemoryManager
workdir = os.path.expandvars(r'%USERPROFILE%\.qwenpaw\workspaces\default')

async def test_start():
    mm = cls(working_dir=workdir, agent_id='default')
    await mm.start()
    assert mm._config is not None, 'FAIL: _config is None after start'
    assert mm._config.enabled, 'FAIL: config not enabled'
    print(f'[6] GraphMemoryManager.start(): config.enabled={mm._config.enabled}, debug={mm._config.debug_mode}')
    print('    PASS')
    return mm

mm = asyncio.run(test_start())

# 7. 前端 JS 文件校验
pkg = os.path.expandvars(r'%APPDATA%\Python\Python312\site-packages\qwenpaw\console\assets')
index_path = os.path.join(pkg, 'index-CfpiNiXc.js')
with open(index_path, 'r', encoding='utf-8', errors='replace') as fh:
    js = fh.read()
has_pcmg = 'pcmg_graph' in js
print(f'[7] Frontend JS has pcmg_graph: {has_pcmg} ({index_path})')
assert has_pcmg, 'FAIL: frontend JS not patched'
print('    PASS')

print()
print('='*60)
print('')
print('ALL 7 CHECKS PASSED!')
print('')
print('Graph memory is fully configured and ready.')
print('')
print('NEXT: Kill all python.exe processes and restart:')
print('  taskkill /f /im python.exe')
print('  python -m qwenpaw app')
print('')
print('After restart, the settings page should show:')
print('  Long-term Memory Backend: pcmg_graph (graph)')
print('And the memory manager should use graph-based memory.')
print('='*60)
