# -*- coding: utf-8 -*-
"""同步 pipeline.py 到 site-packages。"""
import hashlib
import os
import shutil

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    rel = os.path.join("agents", "memory", "pcmg_lite", "pipeline.py")
    a = os.path.join(script_dir, "qwenpaw", rel)
    b = os.path.join(os.path.expandvars(r"%APPDATA%\Python\Python312\site-packages\qwenpaw"), rel)
    shutil.copy2(a, b)
    ha = hashlib.md5(open(a, "rb").read()).hexdigest()[:10]
    hb = hashlib.md5(open(b, "rb").read()).hexdigest()[:10]
    print(f"[SYNC] {rel}: {ha} -> {hb} {'OK' if ha == hb else 'FAIL'}")
    print("DONE")

if __name__ == "__main__":
    main()
