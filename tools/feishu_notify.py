#!/usr/bin/env python3
"""把 signin.py 的运行结果推送到飞书。支持两种通道（按优先级自动选择）：

1. 自定义机器人 webhook：环境变量 FEISHU_WEBHOOK（群机器人 webhook 地址）
2. 开放平台应用（按会话 ID 推送）：FEISHU_APP_ID + FEISHU_APP_SECRET +
   FEISHU_CHAT_ID（oc_ 开头的群会话 ID）。要求：自建应用已开通
   im:message（以应用身份发消息）权限，且机器人已加入目标群。

两种都没配时打印消息体后跳过发送（dry-run，便于验收）。

用法：
    python tools/feishu_notify.py run-result.json

run-result.json：`signin.py auto` 的 stdout（单行 JSON，已脱敏，不含令牌）。

退出码约定（需求 4：猫猫失败不影响签到结论）：
- 签到成功（CLAIMED / ALREADY）→ 退出 0，无论 Buddy 部分成败；
- 签到失败 → 退出 1。
"""
import json
import os
import sys
import urllib.request

SIGNIN_OK = ("CLAIMED", "ALREADY")
OPEN_API = "https://open.feishu.cn/open-apis"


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


def build_post(r):
    """构造飞书 post（富文本）消息的 zh_cn 内容体。"""
    signin_ok = r.get("result") in SIGNIN_OK
    mark = "✅" if signin_ok else "❌"
    sign_parts = ["%s 签到：%s" % (mark, r.get("report") or r.get("result"))]
    if r.get("streak_days") is not None:
        sign_parts.append("连签 %s 天，累计 %s 积分" % (r.get("streak_days"), r.get("total_credits")))

    gresult = r.get("growth_result")
    gmark = "🐱" if gresult == "GROWTH" else ("⚠️" if gresult else "❔")
    growth = r.get("growth") or "无记录"
    note = "（猫猫部分失败不影响签到结论）" if (signin_ok and gresult not in (None, "GROWTH")) else ""
    buddy_parts = ["%s Buddy 加油站（%s）：%s %s" % (gmark, gresult or "未知", growth, note)]

    content = [[{"tag": "text", "text": t}] for t in sign_parts + buddy_parts]
    if r.get("config_warning"):
        content.append([{"tag": "text", "text": "⚙️ %s" % r["config_warning"]}])
    return {"title": "WorkBuddy 每日签到 · %s" % (r.get("result") or "UNKNOWN"),
            "content": scrub(content)}


def post_json(url, payload, headers=None):
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers=dict(headers or {}, **{"Content-Type": "application/json"}),
                                 method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def send_via_app(post_body, app_id, app_secret, chat_id):
    """开放平台应用通道：tenant_access_token -> im/v1/messages（chat_id）。"""
    _, body = post_json(OPEN_API + "/auth/v3/tenant_access_token/internal",
                        {"app_id": app_id, "app_secret": app_secret})
    tok = json.loads(body)
    if tok.get("code") != 0:
        print("获取 tenant_access_token 失败：code=%s msg=%s" % (tok.get("code"), tok.get("msg")))
        return False
    headers = {"Authorization": "Bearer " + tok["tenant_access_token"]}
    payload = {"receive_id": chat_id, "msg_type": "post",
               "content": json.dumps({"zh_cn": post_body}, ensure_ascii=False)}
    status, body = post_json(OPEN_API + "/im/v1/messages?receive_id_type=chat_id", payload, headers)
    out = json.loads(body)
    ok = status == 200 and out.get("code") == 0
    print("feishu app 通道 http=%s code=%s msg=%s" % (status, out.get("code"), out.get("msg")))
    return ok


def send_via_webhook(post_body, webhook):
    status, body = post_json(webhook, {"msg_type": "post", "content": {"post": {"zh_cn": post_body}}})
    print("feishu webhook 通道 http=%s body=%s" % (status, body[:200]))
    return status == 200


def main():
    result_path = sys.argv[1] if len(sys.argv) > 1 else "run-result.json"

    r = load_result(result_path)
    post_body = build_post(r)
    signin_ok = r.get("result") in SIGNIN_OK

    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    app_id = os.environ.get("FEISHU_APP_ID", "").strip()
    app_secret = os.environ.get("FEISHU_APP_SECRET", "").strip()
    chat_id = os.environ.get("FEISHU_CHAT_ID", "").strip()

    sent = False
    if app_id and app_secret and chat_id:
        sent = send_via_app(post_body, app_id, app_secret, chat_id)
    elif webhook:
        sent = send_via_webhook(post_body, webhook)
    else:
        print("[dry-run] 未设置 FEISHU_WEBHOOK 或 FEISHU_APP_ID/SECRET+FEISHU_CHAT_ID，跳过发送。消息体：")
        print(json.dumps({"msg_type": "post", "content": {"post": {"zh_cn": post_body}}},
                         ensure_ascii=False, indent=2))

    # 需求 4：退出码只看签到结果，猫猫成败与飞书是否送达都不影响
    return 0 if signin_ok else 1


if __name__ == "__main__":
    sys.exit(main())
