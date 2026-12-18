"""Administrator-controlled normal school login in a dedicated browser thread."""
import hashlib
import importlib.util
import json
import logging
import os
import queue
import re
import secrets
import shutil
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from Crypto.Cipher import AES

from . import academic_mail
from .academic import ROOT, AcademicError, _key

DIRECTORY = ROOT / "data" / "academic"
CREDENTIALS = DIRECTORY / "credentials.enc"
PROFILE = DIRECTORY / "managed-browser-profile"
BROWSER_SESSION = DIRECTORY / "browser-session.enc"
MAINTENANCE = DIRECTORY / "maintenance.json"
SCHOOL_LOGIN = "https://tls.ccsut.cn/admin/login"
SCHOOL_HOME = "https://tls.ccsut.cn/admin"
PHONE_RE = re.compile(r"^1[0-9]{10}$")
ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_.@-]{2,64}$")
LOGIN_METHODS = {"sms", "wechat", "password"}
GATEWAY_RECOVERY_SECONDS = 20
GATEWAY_TIMEOUT_SECONDS = 60
LANDING_SETTLE_SECONDS = 3
MAX_TIMETABLE_REDIRECTS = 2
LOGIN_IDLE_SECONDS = 600
_lock = threading.RLock()
_commands = queue.Queue(maxsize=8)
_thread = None
_stop_event = threading.Event()
_state = {"state": "not_started", "message": "尚未启动学校登录"}
_frame_bytes = b""
_frame_media_type = "image/png"
_last_recheck_trigger = 0.0
RECHECK_COOLDOWN_SECONDS = 60


def maintenance_settings():
    try:
        data = json.loads(MAINTENANCE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_maintenance(**changes):
    with _lock:
        data = maintenance_settings()
        data.update(changes)
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        temporary = MAINTENANCE.with_name("maintenance-" + secrets.token_hex(8) + ".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        if os.name != "nt":
            temporary.chmod(0o600)
        temporary.replace(MAINTENANCE)


def retry_delay(attempt):
    return min(300, 30 * 2 ** min(max(attempt - 1, 0), 4))


def supervise(job, visible=False):
    attempt = 0
    while not _stop_event.is_set():
        outcome = run(job, visible=visible)
        if _stop_event.is_set():
            break
        if outcome == "handoff":
            visible = False
            update("recovering", "人工登录已验证，正在交接后台维护", visible=False)
            continue
        if status()["state"] != "error":
            break
        with _lock:
            if _state.pop("verified_this_attempt", False):
                attempt = 0
        attempt += 1
        delay = retry_delay(attempt)
        update("retrying", f"会话维护异常，{delay} 秒后自动重试", retry_attempt=attempt,
               next_retry_at=(datetime.now(UTC) + timedelta(seconds=delay)).isoformat(), visible=False)
        if _stop_event.wait(delay):
            break
        visible = False
        update("recovering", "正在恢复学校浏览器会话", next_retry_at=None, diagnostic=False)
    if _stop_event.is_set():
        update("stopped", "已停止学校登录维护", next_retry_at=None, visible=False)


def resume():
    if maintenance_settings().get("enabled") is not True:
        return
    try:
        method = maintenance_settings().get("login_method")
        start(automatic=True, method=method if method in LOGIN_METHODS else "sms")
    except (AcademicError, OSError) as error:
        update("needs_login", "无法自动恢复，请检查浏览器依赖和学校账号凭据后重新发起维护",
               error_type=getattr(error, "code", type(error).__name__))


def shutdown():
    stop(preserve_enabled=True)
    thread = _thread
    if thread and thread.is_alive():
        thread.join(timeout=60)


def save_credentials(account, password=None, *, clear_password=False):
    with _lock:
        account = (account or "").strip()
        if password is not None:
            if not isinstance(password, str) or len(password) > 128 or "\r" in password or "\n" in password:
                raise AcademicError("credentials_invalid", "学校密码格式无效", 422)
        try:
            existing = credentials()
        except AcademicError:
            existing = {}
        changed = existing.get("account") != account
        if password:
            final_password = password
        elif clear_password or changed:
            final_password = ""
        else:
            final_password = existing.get("password", "")
        if final_password:
            if not ACCOUNT_RE.fullmatch(account):
                raise AcademicError("credentials_invalid", "请输入有效的学校账号（学号、用户名或手机号）", 422)
        elif not PHONE_RE.fullmatch(account):
            raise AcademicError("credentials_invalid", "未填写密码时，请输入学校绑定的 11 位手机号（或填写密码保存学校账号）", 422)
        if changed:
            if _thread and _thread.is_alive():
                raise AcademicError("login_running", "请先停止登录维护，再更换学校账号", 409)
            clear_login_state()
            save_maintenance(last_verified_at=None)
            _state.pop("last_verified_at", None)
        elif _thread and _thread.is_alive():
            raise AcademicError("login_running", "请先停止登录维护，再修改学校凭据", 409)
        payload = {"account": account}
        if final_password:
            payload["password"] = final_password
        cipher = AES.new(_key(), AES.MODE_GCM, nonce=os.urandom(12))
        raw, tag = cipher.encrypt_and_digest(json.dumps(payload).encode())
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        temporary = CREDENTIALS.with_name("credentials-" + secrets.token_hex(8) + ".tmp")
        temporary.write_bytes(cipher.nonce + tag + raw)
        if os.name != "nt":
            temporary.chmod(0o600)
        temporary.replace(CREDENTIALS)


def credentials():
    try:
        raw = CREDENTIALS.read_bytes()
        cipher = AES.new(_key(), AES.MODE_GCM, nonce=raw[:12])
        saved = json.loads(cipher.decrypt_and_verify(raw[28:], raw[12:28]))
        result = {"account": saved["account"]}
        if saved.get("password"):
            result["password"] = saved["password"]
        return result
    except Exception as error:
        raise AcademicError("credentials_unavailable", "请保存学校账号凭据；密钥变更后需重新保存", 503) from error



def save_browser_session(context):
    # Chromium does not retain session cookies when the browser closes.
    cookies = [cookie for cookie in context.cookies()
               if cookie["domain"].lstrip(".") == "ccsut.cn"
               or cookie["domain"].lstrip(".").endswith(".ccsut.cn")]
    cipher = AES.new(_key(), AES.MODE_GCM, nonce=os.urandom(12))
    raw, tag = cipher.encrypt_and_digest(json.dumps(cookies).encode())
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    temporary = BROWSER_SESSION.with_name("browser-session-" + secrets.token_hex(8) + ".tmp")
    temporary.write_bytes(cipher.nonce + tag + raw)
    if os.name != "nt":
        temporary.chmod(0o600)
    temporary.replace(BROWSER_SESSION)


def restore_browser_session(context):
    if not BROWSER_SESSION.exists():
        return
    try:
        raw = BROWSER_SESSION.read_bytes()
        cipher = AES.new(_key(), AES.MODE_GCM, nonce=raw[:12])
        cookies = json.loads(cipher.decrypt_and_verify(raw[28:], raw[12:28]))
        context.add_cookies(cookies)
    except Exception:
        # Expired or undecryptable state falls back to the normal SMS login.
        return

def update(state, message, **details):
    with _lock:
        previous = _state.get("state")
        _state.update(state=state, message=message, checked_at=datetime.now(UTC).isoformat(), **details)
    if previous != state:
        logging.getLogger(__name__).info("School maintenance state: %s -> %s (%s)", previous, state, details.get("error_type", ""))
    try:
        settings = maintenance_settings()
        if state == "connected":
            academic_mail.connection_event("connected")
        elif state == "stopped" and not settings.get("enabled"):
            academic_mail.connection_event("stopped")
        elif settings.get("enabled") and ((state == "error" and details.get("error_type") == "gateway_timeout")
                or (state == "retrying" and details.get("retry_attempt", 0) >= 6)):
            academic_mail.connection_event("maintenance_error")
        elif settings.get("enabled") and (state == "needs_login" or
                state in {"ready_for_code", "waiting_code", "waiting_qr", "waiting_password"} and settings.get("last_verified_at")
                and _state.get("automatic") and not _state.get("user_interacting")):
            academic_mail.connection_event("needs_login")
    except Exception as error:
        logging.getLogger(__name__).warning("School mail event unavailable: %s", type(error).__name__)


def status():
    with _lock:
        result = dict(_state)
        for private in ("last_activity", "login_deadline", "frame_box"):
            result.pop(private, None)
        result["login_remaining_seconds"] = max(0, int(_state.get("login_deadline", 0) - time.monotonic()))
        result["saved"] = CREDENTIALS.exists()
        result["running"] = bool(_thread and _thread.is_alive())
        settings = maintenance_settings()
        result["resend_seconds"] = max(0, int(_state.get("resend_after", 0) - time.monotonic() + 0.999))
        result["maintenance_enabled"] = settings.get("enabled") is True
        result["last_verified_at"] = _state.get("last_verified_at") or settings.get("last_verified_at")
    result["has_password"] = False
    if result["saved"]:
        try:
            saved = credentials()
            result["account"] = saved["account"]
            result["has_password"] = bool(saved.get("password"))
        except AcademicError:
            result["message"] = "已保存凭据无法解密，请重新保存"
    result["available"] = importlib.util.find_spec("playwright") is not None
    return result


def start(visible: bool = False, automatic: bool = False, method: str = "sms"):
    if method not in LOGIN_METHODS:
        raise AcademicError("login_method_invalid", "请选择账户密码、短信或微信扫码登录", 422)
    global _thread, _commands, _stop_event, _frame_bytes, _frame_media_type
    if not visible:
        saved = credentials()
        if method == "sms" and not PHONE_RE.fullmatch(saved["account"]):
            raise AcademicError("credentials_invalid", "短信验证码登录需要保存 11 位手机号", 422)
    with _lock:
        if _thread and _thread.is_alive():
            return status()
        if importlib.util.find_spec("playwright") is None:
            raise AcademicError("browser_unavailable", "请安装学校浏览器依赖和 Chromium", 503)
        _commands = queue.Queue(maxsize=8)
        _stop_event = threading.Event()
        save_maintenance(enabled=True, login_method=method)
        job = secrets.token_urlsafe(18)
        _state.clear()
        _frame_bytes = b""
        _frame_media_type = "image/png"
        msg = "已打开可视浏览器，请在弹出的窗口中登录…" if visible else "正在打开学校登录页面"
        _state.update(state="starting", message=msg, job_id=job, visible=visible, automatic=automatic, login_method=method)
        _thread = threading.Thread(target=supervise, args=(job, visible), daemon=True, name="academic-login")
        _thread.start()
    return status()


def command(action, job_id, code=""):
    with _lock:
        if not _thread or not _thread.is_alive() or job_id != _state.get("job_id"):
            raise AcademicError("login_not_running", "登录过程已结束，请重新发起登录", 409)
        interactive = {"ready_for_code", "waiting_code", "waiting_qr", "waiting_password", "security_verification", "sms_unconfirmed", "sending_code"}
        allowed = {
            "send_code": {"ready_for_code", "waiting_code", "sms_unconfirmed"},
            "submit_code": {"waiting_code", "sms_unconfirmed", "sending_code"},
            "submit_password": {"waiting_password"},
            "switch_sms": interactive, "switch_wechat": interactive, "switch_password": interactive,
            "refresh_qr": {"waiting_qr"}, "interact": {"security_verification"},
            "pointer": {"security_verification"}, "stop": set(),
        }
        pointer = validate_pointer(code) if action == "pointer" else None
        # The challenge can finish before the final mouse-up reaches the server.
        if pointer and pointer["type"] in {"up", "cancel"} and _state.get("state") in {
                "sending_code", "sms_unconfirmed", "waiting_code", "submitting", "continuing", "connected"}:
            return status()
        if action != "stop" and _state.get("state") not in allowed.get(action, set()):
            raise AcademicError("login_step_invalid", "当前登录步骤不允许此操作", 409)
        if action == "interact":
            validate_gesture(code)
        if action == "submit_code" and (not code.strip() or len(code) > 32):
            raise AcademicError("code_invalid", "请输入收到的验证码", 422)
        if action == "submit_password":
            if len(code) > 128 or "\r" in code or "\n" in code:
                raise AcademicError("password_invalid", "请输入有效的学校登录密码", 422)
            if not code:
                try:
                    has_saved_pwd = bool(credentials().get("password"))
                except AcademicError:
                    has_saved_pwd = False
                if not has_saved_pwd:
                    raise AcademicError("password_invalid", "请输入学校登录密码", 422)
        if action == "switch_sms":
            try:
                saved_account = credentials().get("account", "")
            except AcademicError:
                saved_account = ""
            if saved_account and not PHONE_RE.fullmatch(saved_account):
                raise AcademicError("credentials_invalid", "短信验证码登录需要保存 11 位手机号，请先停止维护并修改账号", 422)
        if action == "send_code" and time.monotonic() < _state.get("resend_after", 0):
            raise AcademicError("code_rate_limited", "验证码发送间隔为 60 秒，请稍后重试", 429)
        if pointer and pointer["type"] == "move":
            with _commands.mutex:
                pending = _commands.queue
                if pending and pending[-1][0] == "pointer" and json.loads(pending[-1][1])["type"] == "move":
                    pending[-1] = (action, code.strip())
                    _state["last_activity"] = time.monotonic()
                    return status()
        payload_value = code if action == "submit_password" else code.strip()
        try:
            _commands.put_nowait((action, payload_value))
        except queue.Full as error:
            raise AcademicError("login_busy", "操作繁忙，请稍后重试", 429) from error
        if action not in {"stop", "pointer"}:
            _state.update(state="processing", message="正在处理登录操作", user_interacting=True)
        elif action == "stop":
            save_maintenance(enabled=False)
            _stop_event.set()
        if action != "stop":
            _state["last_activity"] = time.monotonic()

    return status()


def stop(preserve_enabled=False):
    if not preserve_enabled:
        save_maintenance(enabled=False)
    _stop_event.set()
    current = status()
    if current["running"]:
        try:
            _commands.put_nowait(("stop", ""))
        except queue.Full:
            pass
    else:
        update("stopped", "已停止学校登录维护", next_retry_at=None, visible=False)


def trigger_recheck():
    """Wake an active connected maintenance loop immediately after an expired query."""
    global _last_recheck_trigger
    with _lock:
        if not _thread or not _thread.is_alive() or _state.get("state") != "connected":
            return False
        now = time.monotonic()
        if now - _last_recheck_trigger < RECHECK_COOLDOWN_SECONDS:
            return False
        try:
            _commands.put_nowait(("recheck", ""))
        except queue.Full:
            return False
        _last_recheck_trigger = now
        return True


def clear_login_state():
    from . import academic
    BROWSER_SESSION.unlink(missing_ok=True)
    # Resolve and check the fixed profile path before recursive removal.
    profile = PROFILE.resolve()
    if profile.parent != DIRECTORY.resolve() or profile.name != "managed-browser-profile":
        raise RuntimeError("Unexpected browser profile path")
    if profile.exists():
        shutil.rmtree(profile)
    academic.clear_connection()


def delete_credentials():
    with _lock:
        if status()["running"]:
            raise AcademicError("login_running", "请先停止登录维护，再删除凭据", 409)
        CREDENTIALS.unlink(missing_ok=True)
        clear_login_state()
        save_maintenance(enabled=False, last_verified_at=None)
        update("not_started", "学校账号凭据已删除")


def school_module():
    spec = importlib.util.spec_from_file_location("academic_session_worker", ROOT / "scripts" / "academic_session_worker.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_pointer(raw):
    try:
        event = json.loads(raw)
        if not isinstance(event, dict) or event.get("type") not in {"down", "move", "up", "cancel"}:
            raise ValueError()
        validate_gesture(json.dumps([[event.get("x"), event.get("y")]]))
        return event
    except (ValueError, TypeError):
        raise AcademicError("pointer_invalid", "验证操作无效，请刷新画面重试", 422)


def validate_gesture(raw):
    try:
        points = json.loads(raw)
        if not isinstance(points, list) or not 1 <= len(points) <= 80:
            raise ValueError()
        for point in points:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError()
            if any(isinstance(v, bool) or not isinstance(v, int | float) or not 0 <= v <= 1 for v in point):
                raise ValueError()
        return points
    except (ValueError, TypeError):
        raise AcademicError("gesture_invalid", "验证操作坐标无效，请刷新画面重试", 422)


def security_visible(page):
    return page.get_by_text("安全验证", exact=True).filter(visible=True).count() > 0 or page.get_by_text("拖动滑块完成拼图", exact=True).filter(visible=True).count() > 0


def sms_sent(page):
    # A countdown on the school's send button is evidence that it accepted sending.
    button = sms_form(page).locator("button").filter(has_text=re.compile(r"[0-9]+\s*[sS秒]|(?:验证码|获取|发送|重发).*[（(]\s*[0-9]+"))
    return button.filter(visible=True).count() > 0


def _captcha_clip(page):
    size = page.viewport_size or {"width": 1280, "height": 800}
    for selector in ("#tianai-captcha-box", "#tianai-captcha"):
        candidate = page.locator(selector).filter(visible=True)
        if not candidate.count():
            continue
        box = candidate.first.bounding_box()
        if box and 120 <= box["width"] <= size["width"] * 0.85 and 120 <= box["height"] <= size["height"] * 0.9:
            x = max(0, box["x"] - 16)
            y = max(0, box["y"] - 16)
            right = min(size["width"], box["x"] + box["width"] + 16)
            bottom = min(size["height"], box["y"] + box["height"] + 16)
            return {"x": x, "y": y, "width": right - x, "height": bottom - y}
    return None


def current_frame(after=""):
    with _lock:
        version = _state.get("frame_version", "")
        if after and version == after:
            return None, "", version
        if _frame_bytes:
            return _frame_bytes, _frame_media_type, version
    path = DIRECTORY / "login-interaction.png"
    try:
        return path.read_bytes(), "image/png", version
    except FileNotFoundError:
        return b"", "", version


def _pointer_coords(page, x_norm, y_norm):
    with _lock:
        box = _state.get("frame_box")
    if not box:
        size = page.viewport_size
        box = {"x": 0, "y": 0, "width": size["width"], "height": size["height"]}
    return box["x"] + x_norm * box["width"], box["y"] + y_norm * box["height"]


def _next_pointer_command():
    with _commands.mutex:
        if _commands.queue and _commands.queue[0][0] == "pointer":
            return _commands.queue.popleft()
    return None


def capture_interaction(page, qr=False):
    global _frame_bytes, _frame_media_type
    if urlsplit(page.url).hostname != "auth.ccsut.cn":
        return False
    box = None
    if qr:
        target = DIRECTORY / "login-interaction.png"
        temporary = DIRECTORY / "login-interaction.tmp.png"
        image = page.locator('img[alt="打开微信，扫码登录"]').filter(visible=True)
        ready_image = image.count() > 0 and image.first.evaluate("(e) => e.complete && e.naturalWidth > 0")
        panel = page.locator(".two-code").filter(visible=True)
        if panel.count() and (ready_image or panel.first.locator("#msg, #msg2").filter(visible=True).count() > 0):
            panel.first.screenshot(path=str(temporary), timeout=3000)
        elif ready_image:
            image.first.screenshot(path=str(temporary), timeout=3000)
        else:
            return False
        if os.name != "nt":
            temporary.chmod(0o600)
        temporary.replace(target)
        data = target.read_bytes()
        media_type = "image/png"
    else:
        box = _captcha_clip(page)
        if box is not None:
            data = page.screenshot(clip=box, type="jpeg", quality=68)
        else:
            style = page.add_style_tag(content="input,textarea { visibility: hidden !important; }")
            try:
                data = page.screenshot(full_page=False, type="jpeg", quality=62)
            finally:
                style.evaluate("el => el.remove()")
        media_type = "image/jpeg"
    with _lock:
        _frame_bytes = data or b""
        _frame_media_type = media_type
        _state.update(frame_version=secrets.token_hex(8), frame_job=_state.get("job_id"), frame_box=box)
    return True


def prepare_wechat(page, refresh=False):
    if urlsplit(page.url).hostname != "auth.ccsut.cn":
        return False
    if refresh:
        page.reload(wait_until="domcontentloaded", timeout=30000)
    tab = page.get_by_role("tab", name="扫码登录", exact=True)
    tab.wait_for(state="visible", timeout=15000)
    tab.click()
    image = page.locator('img[alt="打开微信，扫码登录"]').filter(visible=True)
    image.first.wait_for(state="visible", timeout=10000)
    page.wait_for_function("() => { const e = document.querySelector('img[alt=\"打开微信，扫码登录\"]'); return e && e.complete && e.naturalWidth > 0; }", timeout=10000)
    if not capture_interaction(page, qr=True):
        return False
    update("waiting_qr", "请用微信扫描二维码并在手机确认；仅使用预期的学校账号", login_method="wechat", diagnostic=False)
    return True


def select_login(page, account):
    method = status().get("login_method", "sms")
    if method == "wechat":
        return prepare_wechat(page)
    if method == "password":
        return prepare_password(page, account)
    return prepare(page, account)


def sms_form(page):
    return page.locator("form").filter(has=page.locator('input[formcontrolname="code"]')).filter(visible=True)


def password_form(page):
    return page.locator("form").filter(has=page.locator('input[formcontrolname="password"]')).filter(visible=True)


def prepare_password(page, account):
    if urlsplit(page.url).hostname != "auth.ccsut.cn":
        return False
    tab = page.get_by_role("tab", name="密码登录", exact=True)
    if not tab.count():
        return False
    tab.click()
    form = password_form(page)
    user_input = form.locator('input[formcontrolname="username"]')
    user_input.wait_for(state="visible", timeout=10000)
    if account:
        user_input.fill(account)
    return True


def prepare(page, account):
    if urlsplit(page.url).hostname != "auth.ccsut.cn":
        return False
    tab = page.get_by_role("tab", name="验证码登录", exact=True)
    if not tab.count():
        return False
    tab.click()
    form = sms_form(page)
    form.locator('input[formcontrolname="username"]').fill(account)
    return True


def page_error(page, include_bridge_errors=True, method="sms"):
    messages = page.locator('[role="alert"],.ant-message-notice-content,.ant-form-item-explain-error,.el-message__content,.ivu-message-notice-content,.ivu-form-item-error-tip,.error').all_text_contents()
    text = "；".join(messages)
    try:
        bridge_errors = page.evaluate("() => (window.bridgeData && window.bridgeData.errors) ? window.bridgeData.errors.join('；') : ''")
        if bridge_errors and include_bridge_errors:
            text = text + "；" + bridge_errors
    except Exception:
        pass
    for label in ("验证码错误", "验证码已过期", "验证码过期", "密码错误", "账号或密码错误", "验证码不能为空",
                  "用户名或密码错误", "账号不存在", "账号已锁定", "账户已锁定", "密码不能为空", "用户名不能为空",
                  "验证码不正确", "请先获取验证码", "请拖动", "安全验证",
                  "Captcha is wrong", "Username or Password is invalid", "Bad credentials", "Invalid credentials",
                  "Account locked", "Login Failed"):
        if label.lower() in text.lower():
            if "captcha" in label.lower():
                return "验证码错误"
            if any(k in label.lower() for k in ("password", "username", "credentials")):
                return "账号或密码错误"
            if "locked" in label.lower():
                return "账号已锁定，请稍后再试"
            if label == "Login Failed":
                if method == "password":
                    return "学校拒绝了本次登录，请检查账号密码或切换登录方式"
                return "学校拒绝了本次登录，请重新获取验证码后重试"
            return label
    return ""


class LoginSubmission:
    """Read errors only after this attempt receives a response or a new document."""

    def __init__(self, page, method="sms"):
        self.page = page
        self.method = method
        self.document = page.evaluate("() => performance.timeOrigin")
        self.path = urlsplit(page.url).path
        self.response_finished = False
        self.previous_error = page_error(page, include_bridge_errors=False, method=method)
        page.on("requestfinished", self._finished)

    def _finished(self, request):
        location = urlsplit(request.url)
        if (request.method == "POST" and location.hostname == "auth.ccsut.cn"
                and location.path == self.path):
            self.response_finished = True

    def error(self):
        try:
            document = self.page.evaluate("() => performance.timeOrigin")
        except Exception:
            # Navigation may replace the execution context between loop ticks.
            return ""
        if document != self.document:
            return page_error(self.page, method=self.method)
        if self.response_finished:
            # bridgeData belongs to the document's previous login response.
            error = page_error(self.page, include_bridge_errors=False, method=self.method)
            return error if error != self.previous_error else ""
        return ""

    def close(self):
        self.page.remove_listener("requestfinished", self._finished)


def report_login_error(error, method=None):
    current_method = method or status().get("login_method", "sms")
    if current_method == "password":
        update("waiting_password", "学校提示：" + error + "，请核对密码后重试或切换登录方式", diagnostic=True)
    elif error in {"验证码错误", "验证码不正确", "验证码不能为空"}:
        update("waiting_code", "学校提示：" + error + "，请重新输入验证码后提交", diagnostic=True)
    else:
        update("ready_for_code", "学校提示：" + error, diagnostic=True)


def capture_login_page(page):
    # Hide every input and QR image before capture; no password/code enters the image.
    screenshot = DIRECTORY / "login-page.png"
    style = page.add_style_tag(content="input,textarea,img,canvas { visibility: hidden !important; }")
    try:
        page.screenshot(path=str(screenshot), full_page=False)
        if os.name != "nt":
            screenshot.chmod(0o600)
    finally:
        style.evaluate("el => el.remove()")



def continue_school_login(page):
    location = urlsplit(page.url)
    if location.hostname != "tls.ccsut.cn" or location.path.rstrip("/") != "/admin/login":
        return False
    # Only use SSO: the account-login form does not accept the SSO session.
    button = page.get_by_text("统一认证登录", exact=True).filter(visible=True)
    if not button.count():
        tab = page.get_by_text("统一认证", exact=True).filter(visible=True)
        if not tab.count():
            return False
        tab.first.click(timeout=5000)
    # The panel may render asynchronously; never fall back to ordinary login.
    button.first.wait_for(state="visible", timeout=10000)
    button.first.click(timeout=5000)
    return True


def _timetable_ready(page):
    return bool(
        (page.locator("#xm").count() and page.locator(".list_sslct").count())
        or (page.locator("#xnxq").count() and page.locator("#xhid").count())
    )


def _is_student_access_denied(page):
    try:
        return page.evaluate("() => (document.body && document.body.innerText || '').trim()") == "Student Access Denied"
    except Exception:
        return False


def _has_school_account_cookie(context, worker):
    try:
        cookies = context.cookies([worker.ENTRY])
        return any(item.get("name") == "username" and item.get("value") for item in cookies)
    except Exception:
        return False


def _verify_and_mark_connected(context, page, worker, account):
    # Phone-based SSO uses a student ID in the username cookie. Only the managed,
    # account-isolated profile may verify that session without comparing unlike IDs.
    expected = "" if re.fullmatch(r"1[0-9]{10}", account or "") else account
    worker.export_verified(context, page, expected)
    save_browser_session(context)
    verified_at = datetime.now(UTC).isoformat()
    save_maintenance(last_verified_at=verified_at)
    update("connected", "学校已连接，自动维护运行中", visible=False,
           last_verified_at=verified_at, next_retry_at=None, retry_attempt=0,
           error_type=None, diagnostic=False, verified_this_attempt=True, automatic=True, user_interacting=False)


def run(job, visible=False):
    try:
        from playwright.sync_api import sync_playwright
        worker = school_module()
        saved = {}
        try:
            saved = credentials()
        except AcademicError:
            pass
        if saved.get("account"):
            owner = hashlib.sha256(saved["account"].encode()).hexdigest()
            marker = PROFILE / "xushi-owner"
            try:
                previous_owner = marker.read_text(encoding="utf-8")
            except OSError:
                previous_owner = None
            if previous_owner != owner:
                clear_login_state()
            PROFILE.mkdir(parents=True, exist_ok=True)
            marker.write_text(owner, encoding="utf-8")
        PROFILE.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            PROFILE.chmod(0o700)
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(PROFILE),
                headless=not visible,
                viewport={"width": 1280, "height": 800}, device_scale_factor=1,
                args=["--start-maximized"] if visible else [],
            )
            context.set_default_timeout(15000)
            restore_browser_session(context)
            page = context.pages[0] if context.pages else context.new_page()
            if visible:
                try:
                    page.bring_to_front()
                except Exception:
                    pass
            submission, pointer_down, pointer_origin = None, False, None
            try:
                page.goto(SCHOOL_HOME, wait_until="domcontentloaded", timeout=45000)
                deadline = time.monotonic() + (900 if visible else 600)
                next_check, ready = 0, False
                next_frame, sms_deadline = 0, 0
                pointer_at = 0
                submit_deadline, continued = 0, 0
                submitted = False
                password_auto_attempted = False
                submission = None
                portal_attempts = 0
                gateway_since, gateway_recovered = None, False
                landing_path, landing_since = None, None
                timetable_redirects = 0

                def submit_password_now(pwd, message):
                    nonlocal submission, submitted, submit_deadline, continued, password_auto_attempted
                    form = password_form(page)
                    form.locator('input[formcontrolname="password"]').fill(pwd)
                    if submission:
                        submission.close()
                    submission = LoginSubmission(page, method="password")
                    submitted = True
                    password_auto_attempted = True
                    submit_deadline, continued = time.monotonic() + 45, 0
                    update("submitting", message, login_method="password", diagnostic=False)
                    form.get_by_role("button", name="登录", exact=True).click()
                    page.wait_for_timeout(800)
                if visible:
                    update("manual_waiting", "已在桌面弹出浏览器窗口，请在窗口中登录（支持密码/验证码/微信扫码）", visible=True)
                while True:
                    if _stop_event.is_set():
                        update("stopped", "已停止学校登录维护")
                        break
                    school_pages = [candidate for candidate in context.pages if not candidate.is_closed()
                                    and urlsplit(candidate.url).hostname in {"auth.ccsut.cn", "zts.ccsut.cn", "tls.ccsut.cn"}]
                    if school_pages:
                        page = school_pages[-1]
                    if page.is_closed():
                        update("needs_login" if visible else "error",
                               "登录窗口已关闭，请重新登录" if visible else "维护浏览器已关闭，等待自动恢复", visible=False)
                        break
                    page.wait_for_timeout(10 if pointer_down else (200 if visible else 100))
                    if ready and time.monotonic() >= next_check:
                        update("checking", "正在检查学校会话")
                        ready = False
                        submitted = False
                        continued = 0
                        if submission:
                            submission.close()
                            submission = None
                        deadline = time.monotonic() + 600
                        timetable_redirects = 0
                        landing_path, landing_since = None, None
                        page.goto(worker.ENTRY, wait_until="domcontentloaded", timeout=45000)
                    with _lock:
                        deadline = max(deadline, _state.get("last_activity", 0) + LOGIN_IDLE_SECONDS)
                        _state["login_deadline"] = deadline if not ready else 0
                    location = urlsplit(page.url)
                    current_path = location.path.rstrip("/") or "/"
                    if location.hostname != "tls.ccsut.cn" or ready:
                        gateway_since, gateway_recovered = None, False
                        landing_path, landing_since = None, None
                        if location.hostname != "tls.ccsut.cn":
                            timetable_redirects = 0
                    with _lock:
                        _state.update(page_host=location.hostname, page_path=current_path)
                    if location.hostname == "tls.ccsut.cn" and _timetable_ready(page):
                        if not ready or time.monotonic() >= next_check:
                            try:
                                _verify_and_mark_connected(context, page, worker, saved.get("account", ""))
                            except AcademicError as error:
                                if (error.code == "connection_expired" and not visible
                                        and status().get("login_method") == "password"
                                        and saved.get("password") and not password_auto_attempted):
                                    ready = False
                                    submitted = False
                                    continued = 0
                                    if submission:
                                        submission.close()
                                        submission = None
                                    deadline = time.monotonic() + 600
                                    update("recovering", "检测到学校会话已失效，正在使用账号密码自动重新登录")
                                    context.clear_cookies()
                                    page.goto(SCHOOL_HOME, wait_until="domcontentloaded", timeout=45000)
                                    continue
                                raise
                            portal_attempts = 0
                            timetable_redirects = 0
                            password_auto_attempted = False
                            submitted = False
                            if submission:
                                submission.close()
                                submission = None
                            ready, next_check = True, time.monotonic() + 600
                            if visible:
                                page.wait_for_timeout(2000)
                                return "handoff"
                    elif location.hostname == "zts.ccsut.cn" and location.path == "/portal/shortcut.html":
                        # This entry finalizes/reuses the school session; the timetable
                        # and ordinary login URLs can both bounce back to the campus portal.
                        # Allow the portal's asynchronous SSO redirect to finish.
                        page.wait_for_timeout(1500)
                        if urlsplit(page.url).hostname != 'zts.ccsut.cn':
                            continue
                        portal_attempts += 1
                        if portal_attempts > 3:
                            update("needs_login", "学校门户与教务系统跳转未完成，请重新启动维护并完成登录")
                            break
                        submit_deadline = time.monotonic() + 45
                        update("continuing", "正在恢复教务系统会话")
                        page.goto(SCHOOL_HOME, wait_until="domcontentloaded", timeout=45000)
                    elif location.hostname == "tls.ccsut.cn":
                        now = time.monotonic()
                        if gateway_since is None:
                            gateway_since = now
                        if current_path != landing_path:
                            landing_path, landing_since = current_path, now
                        entry_path = urlsplit(worker.ENTRY).path.rstrip("/")
                        if not visible and now - gateway_since >= GATEWAY_TIMEOUT_SECONDS:
                            if _has_school_account_cookie(context, worker) and hasattr(worker, "export_verified"):
                                try:
                                    _verify_and_mark_connected(context, page, worker, saved.get("account", ""))
                                    portal_attempts = 0
                                    timetable_redirects = 0
                                    password_auto_attempted = False
                                    submitted = False
                                    if submission:
                                        submission.close()
                                        submission = None
                                    ready, next_check = True, time.monotonic() + 600
                                    continue
                                except (AcademicError, ValueError):
                                    raise
                                except Exception:
                                    pass
                            capture_login_page(page)
                            error_type = "gateway_timeout" if current_path in {"/admin", "/admin/login", entry_path} else "unexpected_landing"
                            update("error", f"教务系统页面加载超时（{current_path}），正在等待自动恢复；尚未确认查询连接失效",
                                   diagnostic=True, error_type=error_type, page_path=current_path)
                            break
                        if (not visible and not gateway_recovered and current_path != entry_path
                                and _is_student_access_denied(page)):
                            gateway_recovered = True
                            submit_deadline = time.monotonic() + 45
                            update("continuing", "正在切换至学生端课表页面验证连接")
                            page.goto(worker.ENTRY, wait_until="domcontentloaded", timeout=30000)
                            continue
                        if (not visible and not gateway_recovered and current_path == "/admin"
                                and now - gateway_since >= GATEWAY_RECOVERY_SECONDS):
                            gateway_recovered = True
                            submit_deadline = time.monotonic() + 45
                            update("continuing", "教务系统首页加载较慢，正在尝试直接验证课表连接")
                            page.goto(worker.ENTRY, wait_until="domcontentloaded", timeout=30000)
                            continue
                        # Handle the school gateway in every phase, including profile recovery.
                        if current_path == "/admin":
                            # The gateway initially renders a loading document. Wait for the
                            # authenticated dashboard marker before navigating away from it.
                            if (page.locator("iframe").count()
                                    or page.locator('a[href*="/admin/caslogout"]').count()):
                                update("checking", "已进入教务系统，正在验证课表连接")
                                page.goto(worker.ENTRY, wait_until="domcontentloaded", timeout=45000)
                                continued = 0
                        elif current_path == "/admin/login":
                            if not continued or time.monotonic() - continued >= 10:
                                if continue_school_login(page):
                                    continued = time.monotonic()
                                    submit_deadline = time.monotonic() + 45
                                    update("continuing", "正在通过统一认证进入教务系统")
                        elif continued and time.monotonic() - continued >= 3:
                            # Leave the login page's navigation alone until it reaches the school.
                            page.goto(worker.ENTRY, wait_until="domcontentloaded", timeout=45000)
                            continued = 0
                        elif current_path != entry_path and now - landing_since >= LANDING_SETTLE_SECONDS:
                            if timetable_redirects < MAX_TIMETABLE_REDIRECTS:
                                timetable_redirects += 1
                                landing_since = now
                                update("checking", "已进入教务系统，正在跳转课表页面验证连接")
                                page.goto(worker.ENTRY, wait_until="domcontentloaded", timeout=45000)
                            elif _has_school_account_cookie(context, worker) and hasattr(worker, "export_verified"):
                                _verify_and_mark_connected(context, page, worker, saved.get("account", ""))
                                portal_attempts = 0
                                timetable_redirects = 0
                                password_auto_attempted = False
                                submitted = False
                                if submission:
                                    submission.close()
                                    submission = None
                                ready, next_check = True, time.monotonic() + 600
                                if visible:
                                    page.wait_for_timeout(2000)
                                    return "handoff"
                    elif status()["state"] in ("submitting", "continuing", "manual_waiting"):
                        current_method = status().get("login_method", "sms")
                        if (not visible and submitted and location.hostname == "auth.ccsut.cn"
                                and current_method == "password" and security_visible(page)):
                            submitted = False
                            update("security_verification", "学校触发了安全验证，请在下方学校画面手动拖动滑块", diagnostic=False)
                            next_frame = 0
                            continue
                        error = submission.error() if submitted and submission else page_error(page, method=current_method)
                        if (not visible and not submitted and location.hostname == "auth.ccsut.cn"
                                and saved.get("account") and select_login(page, saved["account"])):
                            if current_method == "sms":
                                update("ready_for_code", "手机号已填入，请点击获取验证码")
                            elif current_method == "password":
                                if saved.get("password") and not password_auto_attempted:
                                    submit_password_now(saved["password"], "已填入账号密码，正在自动登录教务系统")
                                else:
                                    update("waiting_password", "账号已填入，请输入学校登录密码")
                        elif error and location.hostname == "auth.ccsut.cn" and not visible:
                            if current_method == "password":
                                prepare_password(page, saved.get("account", ""))
                            else:
                                prepare(page, saved["account"])
                            capture_login_page(page)
                            submitted = False
                            report_login_error(error, method=current_method)
                        elif not visible and time.monotonic() > submit_deadline:
                            if location.hostname == "auth.ccsut.cn":
                                capture_login_page(page)
                                submitted = False
                                if current_method == "password":
                                    update("waiting_password", "学校响应较慢，尚未确认登录；可重新提交密码或切换登录方式", diagnostic=True)
                                else:
                                    update("waiting_code", "学校响应较慢，尚未确认登录；可重新提交验证码或切换登录方式", diagnostic=True)
                            else:
                                update("needs_login", "登录停留在中间页面，请反馈当前页面域名")
                                break
                    elif status()["state"] in ("starting", "checking", "recovering"):
                        current_method = status().get("login_method", "sms")
                        if saved.get("account") and select_login(page, saved["account"]):
                            if not visible:
                                if current_method == "sms":
                                    update("ready_for_code", "手机号已填入，请点击获取验证码")
                                elif current_method == "password":
                                    if saved.get("password") and not password_auto_attempted:
                                        submit_password_now(saved["password"], "已填入账号密码，正在自动登录教务系统")
                                    else:
                                        update("waiting_password", "账号已填入，请输入学校登录密码")
                        elif time.monotonic() > deadline:
                            update("needs_login", "学校登录页面未能自动处理，请使用高级连接或稍后重试")
                            break
                    if pointer_down:
                        challenge_open = security_visible(page)
                        if not challenge_open or time.monotonic() - pointer_at > 5:
                            if challenge_open and pointer_origin:
                                page.mouse.move(*pointer_origin)
                            page.mouse.up()
                            pointer_down, pointer_origin = False, None
                    current_state = status()["state"]
                    if location.hostname == "auth.ccsut.cn" and current_state in {"waiting_qr", "security_verification", "sending_code", "sms_unconfirmed"}:
                        now = time.monotonic()
                        if current_state in {"security_verification", "sending_code", "sms_unconfirmed"}:
                            challenge_visible = security_visible(page)
                            if current_state == "security_verification" and not challenge_visible:
                                if status().get("login_method", "sms") == "password":
                                    submitted = True
                                    submit_deadline, continued = now + 45, 0
                                    update("submitting", "安全验证已结束，正在等待密码登录结果", diagnostic=False)
                                else:
                                    sms_deadline = now + 30
                                    update("sending_code", "安全验证已结束，正在确认短信发送；收到短信后可输入验证码", diagnostic=False)
                            if status().get("login_method", "sms") != "password":
                                if not pointer_down and sms_sent(page) and not challenge_visible:
                                    update("waiting_code", "学校已开始短信倒计时，请输入收到的验证码", diagnostic=False)
                                elif challenge_visible:
                                    if current_state != "security_verification":
                                        update("security_verification", "请在下方学校画面手动完成安全验证", diagnostic=False)
                                elif sms_deadline and now > sms_deadline and current_state != "sms_unconfirmed":
                                    update("sms_unconfirmed", "尚未确认短信发送；如已收到验证码可直接提交，否则稍后重新获取", diagnostic=True)
                                    capture_login_page(page)
                        if now >= next_frame and status()["state"] in {"waiting_qr", "security_verification"}:
                            try:
                                capture_interaction(page, qr=status()["state"] == "waiting_qr")
                                with _lock:
                                    _state.pop("frame_error", None)
                            except Exception as error:
                                if urlsplit(page.url).hostname == "auth.ccsut.cn":
                                    with _lock:
                                        _state["frame_error"] = "验证画面暂未更新，正在重试"
                                    logging.getLogger(__name__).warning("School frame refresh failed: %s", type(error).__name__)
                            next_frame = now + (0.08 if pointer_down else 1)
                    if (not ready and status()["state"] not in ("submitting", "continuing")
                            and time.monotonic() > deadline):
                        update("needs_login", "长时间未操作，登录已结束，请重新启动登录", visible=False, diagnostic=False)
                        break
                    try:
                        action, code = _commands.get(timeout=0.05 if pointer_down else 0.5)
                    except queue.Empty:
                        continue
                    if action == "stop":
                        update("stopped", "已停止学校登录维护")
                        break
                    if action == "recheck":
                        if ready:
                            next_check = 0
                        continue
                    # Commands queued before successful verification are now obsolete.
                    if ready or status()["state"] in ("submitting", "continuing"):
                        continue
                    if not visible and urlsplit(page.url).hostname != "auth.ccsut.cn":
                        update("needs_login", "学校登录步骤已变化，请重新发起登录")
                        break
                    if action in {"switch_sms", "switch_wechat", "switch_password", "refresh_qr"}:
                        if pointer_down:
                            if pointer_origin:
                                page.mouse.move(*pointer_origin)
                            page.mouse.up()
                            pointer_down, pointer_origin = False, None
                        with _lock:
                            _frame_bytes = b""
                            _state.pop("frame_version", None)
                            _state.pop("frame_job", None)
                            _state.pop("frame_box", None)
                            _state.pop("frame_error", None)
                        # Reload the same SSO URL to dismiss any pending challenge.
                        if action == "switch_sms":
                            if not PHONE_RE.fullmatch(saved.get("account", "")):
                                update("needs_login", "短信验证码登录需要保存 11 位手机号，请先停止维护并修改账号", diagnostic=False)
                                continue
                            page.reload(wait_until="domcontentloaded", timeout=30000)
                            page.get_by_role("tab", name="验证码登录", exact=True).wait_for(state="visible", timeout=15000)
                            if not prepare(page, saved["account"]):
                                update("needs_login", "学校短信入口暂不可用，请重新启动登录", diagnostic=False)
                                continue
                            update("ready_for_code", "手机号已填入，请点击获取验证码", login_method="sms", diagnostic=False)
                        elif action == "switch_password":
                            page.reload(wait_until="domcontentloaded", timeout=30000)
                            page.get_by_role("tab", name="密码登录", exact=True).wait_for(state="visible", timeout=15000)
                            if not prepare_password(page, saved.get("account", "")):
                                update("needs_login", "学校密码登录入口暂不可用，请重新启动登录", diagnostic=False)
                                continue
                            save_maintenance(login_method="password")
                            if saved.get("password"):
                                submit_password_now(saved["password"], "已切换至密码登录，正在自动登录教务系统")
                                deadline = time.monotonic() + LOGIN_IDLE_SECONDS
                                continue
                            update("waiting_password", "已切换至密码登录，请输入密码后提交", login_method="password", diagnostic=False)
                        else:
                            if not prepare_wechat(page, refresh=True):
                                update("needs_login", "学校扫码入口暂不可用，请重新启动登录", diagnostic=False)
                        submitted = False
                        if submission:
                            submission.close()
                            submission = None
                        save_maintenance(login_method=status().get("login_method", "sms"))
                        deadline = time.monotonic() + LOGIN_IDLE_SECONDS
                    elif action == "pointer":
                        while True:
                            event = validate_pointer(code)
                            if not security_visible(page):
                                if pointer_down:
                                    page.mouse.up()
                                    pointer_down, pointer_origin = False, None
                                break
                            if event["type"] == "down":
                                if pointer_down:
                                    if pointer_origin:
                                        page.mouse.move(*pointer_origin)
                                    page.mouse.up()
                                pointer_origin = _pointer_coords(page, event["x"], event["y"])
                                page.mouse.move(*pointer_origin)
                                page.mouse.down()
                                pointer_down = True
                            elif pointer_down:
                                if event["type"] == "cancel":
                                    if pointer_origin:
                                        page.mouse.move(*pointer_origin)
                                    page.mouse.up()
                                    pointer_down, pointer_origin = False, None
                                else:
                                    page.mouse.move(*_pointer_coords(page, event["x"], event["y"]))
                                    if event["type"] == "up":
                                        page.mouse.up()
                                        pointer_down, pointer_origin = False, None
                            pointer_at = time.monotonic()
                            if event["type"] != "move":
                                next_frame = 0
                            nxt = _next_pointer_command()
                            if not nxt:
                                break
                            _, code = nxt
                    elif action == "interact":
                        if urlsplit(page.url).hostname != "auth.ccsut.cn" or not security_visible(page):
                            if status().get("login_method", "sms") == "password":
                                submitted = True
                                submit_deadline, continued = time.monotonic() + 45, 0
                                update("submitting", "安全验证页面已变化，正在确认密码登录结果", diagnostic=False)
                            else:
                                update("sending_code", "安全验证页面已变化，正在确认短信发送结果", diagnostic=False)
                            continue
                        points = validate_gesture(code)
                        page.mouse.move(*_pointer_coords(page, points[0][0], points[0][1]))
                        page.mouse.down()
                        try:
                            for x, y in points[1:]:
                                page.mouse.move(*_pointer_coords(page, x, y))
                                page.wait_for_timeout(16)
                        finally:
                            page.mouse.up()
                        update("security_verification", "已提交手动操作，正在等待学校验证结果", diagnostic=False)
                        next_frame = 0
                    elif action == "send_code":
                        prepare(page, saved["account"])
                        sms_form(page).get_by_role("button", name="获取验证码", exact=True).click()
                        page.wait_for_timeout(800)
                        sms_deadline = time.monotonic() + 30
                        update("sending_code", "正在等待学校确认短信发送；如需安全验证请手动完成", resend_after=time.monotonic() + 60, diagnostic=False)
                    elif action == "submit_code":
                        prepare(page, saved["account"])
                        sms_form(page).locator('input[formcontrolname="code"]').fill(code)
                        if submission:
                            submission.close()
                        submission = LoginSubmission(page, method="sms")
                        submitted = True
                        submit_deadline, continued = time.monotonic() + 45, 0
                        update("submitting", "正在验证登录并等待进入教务系统，请勿重复提交", diagnostic=False)
                        sms_form(page).get_by_role("button", name="登录", exact=True).click()
                        page.wait_for_timeout(800)
                        code = ""
                    elif action == "submit_password":
                        pwd = code or saved.get("password", "")
                        code = ""
                        if not pwd or not saved.get("account"):
                            update("waiting_password", "缺少学校账号或密码，请输入密码后重试", diagnostic=False)
                            continue
                        if not prepare_password(page, saved["account"]):
                            update("needs_login", "学校密码登录入口暂不可用，请重新启动登录", diagnostic=False)
                            pwd = ""
                            continue
                        submit_password_now(pwd, "正在验证账号密码并等待进入教务系统，请勿重复提交")
                        pwd = ""
            finally:
                if submission:
                    submission.close()
                try:
                    if pointer_down:
                        if pointer_origin:
                            page.mouse.move(*pointer_origin)
                        page.mouse.up()
                        pointer_down, pointer_origin = False, None
                    if saved.get("account"):
                        save_browser_session(context)
                except Exception:
                    logging.getLogger(__name__).warning("School browser cleanup could not preserve session")
                context.close()
    except AcademicError as error:
        if error.code in {"connection_expired", "connection_missing", "permission_denied"}:
            update("needs_login", "学校要求重新登录或无查询权限，请管理员完成登录", error_type=error.code)
        else:
            update("error", "学校连接验证失败，等待自动重试", error_type=type(error).__name__)
    except ValueError as error:
        if str(error) == "account_mismatch":
            update("needs_login", "学校登录账号不匹配，请管理员重新登录", error_type="account_mismatch")
        else:
            update("error", "会话验证失败，等待自动重试", error_type=type(error).__name__)
    except Exception as error:
        if visible and type(error).__name__ == "TargetClosedError":
            update("needs_login", "登录窗口已关闭，请重新发起登录", visible=False)
        else:
            update("error", "登录维护异常，等待自动恢复", error_type=type(error).__name__)
    finally:
        while True:
            try:
                _commands.get_nowait()
            except queue.Empty:
                break
