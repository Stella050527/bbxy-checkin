"""BBXY daily check-in using Python's standard library only."""

import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://www.bbxy01.net"
TIMEOUT = 30


class CheckinError(Exception):
    pass


class SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != "www.bbxy01.net" or not newurl.startswith("https://"):
            raise CheckinError("网站跳转到其他域名；请检查网站地址。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(opener, path, data=None, token=None):
    headers = {"User-Agent": "Mozilla/5.0 BBXY-Daily-Checkin/2.0",
               "Referer": BASE_URL + "/user", "Accept": "application/json",
               "Content-Language": "zh-CN"}
    if token:
        headers["Authorization"] = token
    if data is not None:
        headers.update({"Origin": BASE_URL, "X-Requested-With": "XMLHttpRequest",
                        "Content-Type": "application/json"})
        data = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers)
    # A lost POST response can mean the check-in succeeded. Repeating is safe:
    # the server limits check-in to once per day, and the final page is verified.
    for attempt in range(3):
        try:
            with opener.open(req, timeout=TIMEOUT) as response:
                return response.read().decode("utf-8"), response.geturl()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise CheckinError(f"{req.get_method()} {path} 请求失败，HTTP {exc.code}；请检查登录凭据、验证要求或接口变化。") from None
            if attempt == 2:
                raise CheckinError(f"{req.get_method()} {path} 暂时不可用，HTTP {exc.code}，已重试。") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt == 2:
                raise CheckinError("网络连接失败或超时，已重试。") from None
        time.sleep(2 ** (attempt + 1))


def json_object(text):
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        raise CheckinError("网站未返回预期 JSON；可能需要验证或网站接口已变化。") from None
    if not isinstance(value, dict):
        raise CheckinError("网站返回的 JSON 格式不正确。")
    return value


LOGIN_PATH = "/api/v1/bbxy/passport/login"
CHECKIN_PATH = "/api/v1/bbxy/checkin"


def api_data(body):
    data = json_object(body).get("data")
    if not isinstance(data, dict):
        raise CheckinError("接口缺少预期的 data 对象，网站接口可能已变化。")
    return data


def checked_in(opener, token):
    body, _ = request(opener, CHECKIN_PATH, token=token)
    state = api_data(body).get("checked_in")
    if not isinstance(state, bool):
        raise CheckinError("签到状态接口缺少有效的 checked_in 布尔值。")
    return state


def run(email, password, opener=None):
    if not email or not password:
        raise CheckinError("缺少 BBXY_EMAIL 或 BBXY_PASSWORD，请配置 GitHub Actions Secrets。")
    if opener is None:
        opener = urllib.request.build_opener(SameOriginRedirect())
    body, _ = request(opener, LOGIN_PATH, {"email": email, "password": password})
    login = api_data(body)
    if login.get("second_factor"):
        raise CheckinError("登录需要二步验证，请人工处理。")
    # The website sends auth_data verbatim, without adding a Bearer prefix.
    # token is a separate response field and must not replace auth_data.
    token = login.get("auth_data")
    if not isinstance(token, str) or not token.strip():
        raise CheckinError("登录失败，未取得 auth_data；请检查 Secrets、账号或验证要求。")
    if checked_in(opener, token):
        return {"status": "already_checked_in", "message": "今日已签到", "reward_mb": None}
    body, _ = request(opener, CHECKIN_PATH, {}, token=token)
    result = api_data(body)
    code = result.get("code")
    if code not in ("ok", "already"):
        raise CheckinError("签到接口未返回 ok 或 already，无法确认成功。")
    if not checked_in(opener, token):
        raise CheckinError("签到后查询未确认 checked_in=true，无法确认成功。")
    if code == "already":
        return {"status": "already_checked_in", "message": "今日已签到", "reward_mb": None}
    reward = re.search(r"获得了?\s*([\d.]+)\s*MB", str(result.get("msg", "")), re.I)
    return {"status": "checked_in", "message": "签到成功", "reward_mb": reward.group(1) if reward else None}


def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    try:
        result = run(os.environ.get("BBXY_EMAIL", ""), os.environ.get("BBXY_PASSWORD", ""))
        exit_code = 0
    except CheckinError as exc:
        result = {"status": "failed", "message": str(exc), "reward_mb": None}
        exit_code = 1
    except Exception:
        result = {"status": "failed", "message": "发生未预期错误，请检查网站接口与运行环境。", "reward_mb": None}
        exit_code = 1
    result["time_beijing"] = now
    Path("result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write(f"## 百变小樱每日签到\n\n- 北京时间：{now}\n- 结果：{result['message']}\n")
            if result["reward_mb"]:
                stream.write(f"- 奖励流量：{result['reward_mb']} MB\n")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
