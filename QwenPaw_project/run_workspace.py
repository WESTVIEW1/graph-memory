# -*- coding: utf-8 -*-
"""Run QwenPaw from the CURRENT workspace source code.

Usage:
    python QwenPaw_project\\run_workspace.py app --port 9080
"""
import os
import sys

# 1. 强制让工作区代码优先于 site-packages
_WS_ROOT = os.path.dirname(os.path.abspath(__file__))  # QwenPaw_project
sys.path.insert(0, _WS_ROOT)

# 2. 移除可能干扰的 user site-packages 中的 qwenpaw（不删路径，仅确保工作区在前）
#    其实 insert(0) 已足够，因为 sys.path[0] 优先

# 3. 清理环境变量干扰
os.environ.pop("PYTHONPATH", None)

import qwenpaw  # noqa: E402
print(f"[QwenPaw] Using workspace source: {qwenpaw.__file__}", file=sys.stderr)

from qwenpaw.cli.main import cli  # noqa: E402

if __name__ == "__main__":
    sys.argv = ["qwenpaw"] + sys.argv[1:]
    cli()
