# -*- coding: utf-8 -*-
"""步骤1：检查服务器进程 + 清空数据库。

由于服务器进程会持有 DB 连接，先尝试停掉占用 9080 端口的 python 进程。
"""
import os
import sqlite3
import subprocess
import sys
import time

DB = r"C:\Users\wzlin\.qwenpaw\workspaces\default\memory_graph.db"

def find_processes_on_port(port):
    """用 netstat 找到占用指定端口的 PID。"""
    try:
        out = subprocess.check_output(
            ["netstat", "-ano", "-p", "tcp"], text=True, errors="ignore",
        )
        pids = set()
        for line in out.splitlines():
            if f":{port}" in line and "LISTENING" in line:
                parts = line.split()
                if parts:
                    pids.add(parts[-1])
        return pids
    except Exception as e:
        print(f"netstat 失败: {e}")
        return set()

def kill_pids(pids):
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/PID", pid],
                           capture_output=True, timeout=10)
            print(f"  已杀掉 PID {pid}")
        except Exception as e:
            print(f"  杀 PID {pid} 失败: {e}")

def clear_db():
    if not os.path.exists(DB):
        print(f"[!] DB 不存在: {DB}")
        return
    # 先尝试连接
    try:
        conn = sqlite3.connect(DB, timeout=5)
        cur = conn.cursor()
        tables = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()]
        print(f"[DB] 表列表: {tables}")
        for t in tables:
            try:
                cur.execute(f'DELETE FROM "{t}"')
                cnt = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                print(f"  清空 {t}: 剩余 {cnt} 行")
            except Exception as e:
                print(f"  清空 {t} 失败: {e}")
        # 重置序列
        try:
            for t in tables:
                cur.execute(
                    f'DELETE FROM sqlite_sequence WHERE name="{t}"'
                )
        except Exception:
            pass
        conn.commit()
        conn.close()
        print("[DB] 清空完成")
    except sqlite3.OperationalError as e:
        print(f"[DB] 连接失败（可能被锁）: {e}")
        print("[DB] 需要先停止服务器进程再清空")

def main():
    print("=" * 60)
    print("步骤1：清空数据库")
    print("=" * 60)

    # 1. 找到并杀掉 9080 端口的进程
    print("\n[1] 查找 9080 端口占用 ...")
    pids = find_processes_on_port(9080)
    if pids:
        print(f"  占用 9080 的 PID: {pids}")
        kill_pids(pids)
        time.sleep(2)
    else:
        print("  9080 端口无监听")

    # 2. 清空数据库
    print("\n[2] 清空数据库 ...")
    clear_db()

    print("\n[done] 步骤1完成")

if __name__ == "__main__":
    main()
