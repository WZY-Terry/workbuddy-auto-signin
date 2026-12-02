#!/usr/bin/env python3
"""刷新脚本：读本机 WorkBuddy 桌面端登录态，导出明文凭据注入 GitHub Secret。

用法（在本机、有桌面端登录态的机器上运行）：

    python tools/export_token.py

输出一段 JSON（stdout），形如：
    {"auth": {"accessToken": "<明文token>", "endpoint": "..."}, "account": {...}}

把整段 JSON 复制到 GitHub 仓库 Settings → Secrets and variables → Actions，
新建/更新名为 WORKBUDDY_AUTH 的 secret。

安全约定：
- 明文 token 只出现在 stdout（供人复制进 Secrets），不写任何文件；
- 桌面端加密凭据（sym-v1）由本机 WorkBuddy 运行时解密，解密细节不出本机；
- token 有有效期，桌面端续期后旧值失效——失效时重跑本脚本更新 secret 即可；
- 脚本本身和 JSON 都不进 git（tools/export_token.py 无硬编码值，可进仓库）。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import signin  # noqa: E402


def main():
    auth_file, looked_in = signin.find_auth_file()
    if not auth_file:
        print("未找到本机登录凭据，请先登录 WorkBuddy 桌面端。检查过：", file=sys.stderr)
        for p in looked_in:
            print("  - %s" % p, file=sys.stderr)
        return 2

    session = signin.load_session_retry(auth_file)
    try:
        session = signin.resolve_session(session)  # sym-v1 → 明文（走本机运行时解密）
    except signin.AuthError as e:
        out = e.output()
        print("解密失败：%s" % out.get("report"), file=sys.stderr)
        return 1

    auth = dict(session.get("auth") or {})
    cred = {"auth": auth, "account": session.get("account") or {}}
    payload = json.dumps(cred, ensure_ascii=False, separators=(",", ":"))

    print(payload)
    print("", file=sys.stderr)
    print(">>> 上面一行 JSON 就是 WORKBUDDY_AUTH secret 的内容（stdout 专用，未落盘）。",
          file=sys.stderr)
    print(">>> GitHub 仓库 → Settings → Secrets and variables → Actions → New repository"
          " secret，Name 填 WORKBUDDY_AUTH，Secret 粘贴整行。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
