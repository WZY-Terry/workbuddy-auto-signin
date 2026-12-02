#!/usr/bin/env python3
"""把 signin.py 的运行结果推送到飞书群机器人（自定义机器人 webhook）。

用法（在 GitHub Actions runner 或本机）：

    python tools/feishu_notify.py run-result.json [--exit run-exit.txt]

- run-result.json：`signin.py auto` 的 stdout（单行 JSON，脚本已脱敏，不含令牌）。
- FEISHU_WEBHOOK 环境变量：飞书群自定义机器人 webhook 地址；未设置时打印
  消息体后跳过发送（便于本地验收/dry-run）。

退出码约定（需求 4：猫猫失败不影响签到结论）：
- 签到成功（CLAIMED / ALREADY）→ 退出 0，无论 Buddy 部分成败；
- 签到失败 → 退出 1。
"""
import json
import os
import sys
import urllib.request

SIGNIN_OK = ("CLAIMED", "ALREADY")


def load_result(path):
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    out = None
    for line in reversed([l for l in raw.splitlines() if l.strip()]):
        line = line.strip()
        if line.startswith("{"):
            try:
                out = json.loads(line)
                break
            except ValueError:
                continue
    if out is None:
        out = {"result": "ERROR", "report": "无法解析签到输出（原始输出见 Actions 日志）",
               "needs_attention": True}
    return out


def scrub(obj):
    """兜底脱敏：任何字段名含 token/accessToken/authorization 的值直接替换。"""
    if isinstance(obj, dict):
        return {k: ("***" if any(s in k.lower() for s in ("token", "authorization")) else scrub(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def build_payload(r):
    signin_ok = r.get("result") in SIGNIN_OK
    mark = "✅" if signin_ok else "❌"
    sign_parts = ["%s 签到：%s" % (mark, r.get("report") or r.get("result"))]
    if r.get("streak_days") is not None:
        sign_parts.append("连签 %s 天，累计 %s 积分" % (r.get("streak_days"), r.get("total_credits")))

    gresult = r.get("growth_result")
    gmark = "🐱" if gresult == "GROWTH" else ("⚠️" if gresult else "❔")
    growth = r.get("growth") or "无记录"
    note = "（猫猫部分失败不影响签到结论）" if (not signin_ok is False and gresult not in (None, "GROWTH")) else ""
    buddy_parts = ["%s Buddy 加油站（%s）：%s %s" % (gmark, gresult or "未知", growth, note)]

    content = [[{"tag": "text", "text": t}] for t in sign_parts + buddy_parts]
    if r.get("config_warning"):
        content.append([{"tag": "text", "text": "⚙️ %s" % r["config_warning"]}])
    return {"msg_type": "post", "content": {"post": {"zh_cn": {
        "title": "WorkBuddy 每日签到 · %s" % (r.get("result") or "UNKNOWN"),
        "content": scrub(content),
    }}}}


def main():
    result_path = sys.argv[1] if len(sys.argv) > 1 else "run-result.json"

    r = load_result(result_path)
    payload = build_payload(r)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    signin_ok = r.get("result") in SIGNIN_OK
    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    if not webhook:
        print("[dry-run] 未设置 FEISHU_WEBHOOK，跳过发送。消息体：")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        req = urllib.request.Request(
            webhook, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            print("feishu http=%s body=%s" % (resp.status, resp.read().decode("utf-8", "replace")))

    # 需求 4：退出码只看签到结果，猫猫成败不影响
    return 0 if signin_ok else 1


if __name__ == "__main__":
    sys.exit(main())
