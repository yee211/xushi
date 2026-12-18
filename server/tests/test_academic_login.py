"""School credentials and administrator-controlled login lifecycle."""
import queue
import threading
import time
from urllib.parse import urlsplit

import pytest

from app.services import academic_login as login
from app.services.academic import AcademicError


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_SESSION_SECRET", "test-key-" + "x" * 40)
    monkeypatch.setattr(login, "DIRECTORY", tmp_path)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr("app.services.academic.CONFIG_FILE", tmp_path / "connection.enc")
    monkeypatch.setattr(login, "CREDENTIALS", tmp_path / "credentials.enc")
    monkeypatch.setattr(login, "BROWSER_SESSION", tmp_path / "browser-session.enc")
    monkeypatch.setattr(login, "MAINTENANCE", tmp_path / "maintenance.json")
    monkeypatch.setattr(login, "_stop_event", threading.Event())
    monkeypatch.setattr(login, "_thread", None)
    monkeypatch.setattr(login, "_commands", queue.Queue(maxsize=8))
    monkeypatch.setattr(login, "_state", {"state": "not_started", "message": "test"})
    monkeypatch.setattr(login, "_frame_bytes", b"")
    monkeypatch.setattr(login, "_frame_media_type", "image/png")
    monkeypatch.setattr(login, "_last_recheck_trigger", 0.0)
    monkeypatch.setattr(login.academic_mail, "connection_event", lambda state: None)


def test_credentials_are_encrypted_and_never_return_password():
    login.save_credentials("13800138000")
    assert b"13800138000" not in login.CREDENTIALS.read_bytes()
    assert login.credentials() == {"account": "13800138000"}
    result = login.status()
    assert result["account"] == "13800138000"
    assert "password" not in result
    login.delete_credentials()
    assert not login.status()["saved"]


def test_mail_events_only_when_relogin_is_required(monkeypatch):
    events = []
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    login.save_maintenance(enabled=True)
    login.update("waiting_code", "首次登录")
    login.update("retrying", "网络重试")
    assert events == []
    login.save_maintenance(last_verified_at="2026-10-09T14:00:00+00:00")
    login._state["automatic"] = True
    login.update("waiting_code", "会话失效，需要验证码")
    login.update("connected", "恢复成功")
    login.update("stopped", "服务重启")
    assert events == ["needs_login", "connected"]
    login.save_maintenance(enabled=False)
    login.update("stopped", "管理员停止")
    assert events[-1] == "stopped"


def test_mail_storage_error_does_not_break_login(monkeypatch):
    def failed(state):
        raise OSError("存储不可用")
    monkeypatch.setattr(login.academic_mail, "connection_event", failed)
    login.update("connected", "连接成功")
    assert login.status()["state"] == "connected"


def test_changed_key_fails_closed(monkeypatch):
    monkeypatch.setenv("ACADEMIC_CREDENTIAL_SECRET", "x" * 40)
    login.save_credentials("13800138000")
    monkeypatch.setenv("ACADEMIC_CREDENTIAL_SECRET", "different-" + "y" * 40)
    with pytest.raises(AcademicError):
        login.credentials()
    assert "password" not in login.status()


class Running:
    def is_alive(self):
        return True


def test_code_only_accepted_in_current_waiting_job(monkeypatch):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="waiting_code")
    with pytest.raises(AcademicError):
        login.command("submit_code", "old-job", "123456")
    login.command("submit_code", "job", "123456")
    assert login._commands.get_nowait() == ("submit_code", "123456")
    assert "123456" not in str(login.status())
    with pytest.raises(AcademicError):
        login.command("submit_code", "job", "123456")


def test_send_code_cooldown_and_stop(monkeypatch):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="waiting_code", resend_after=time.monotonic() + 60)
    with pytest.raises(AcademicError) as error:
        login.command("send_code", "job")
    assert error.value.status == 429
    login.stop()
    assert login._commands.get_nowait()[0] == "stop"
    with pytest.raises(AcademicError):
        login.delete_credentials()


def test_prepare_never_fills_another_origin():
    class Page:
        url = "https://example.com/login"
        def get_by_role(self, *args, **kwargs):
            pytest.fail("must not touch unknown origin")
    assert not login.prepare(Page(), "13800138000")


@pytest.fixture
def school_page():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True)
        page = browser.new_page()
        yield page
        browser.close()


@pytest.mark.parametrize("delay,already_selected", [(0, False), (900, False), (0, True)])
def test_continue_school_login_waits_for_sso_panel(school_page, delay, already_selected):
    page = school_page
    html = f"""<button onclick="setTimeout(() => document.querySelector('#sso').hidden=false, {delay})">统一认证</button>
        <button onclick="window.wrongLogin=true">登录</button>
        <div hidden>统一认证登录</div>
        <button id="sso" {'hidden' if not already_selected else ''}
            onclick="window.ssoClicked=true">统一认证登录</button>"""
    page.route("https://tls.ccsut.cn/**", lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
    page.goto("https://tls.ccsut.cn/admin/login")
    assert login.continue_school_login(page)
    assert page.evaluate("window.ssoClicked === true && !window.wrongLogin")


def test_continue_school_login_does_not_click_other_school_pages(school_page):
    school_page.route("https://tls.ccsut.cn/**", lambda route: route.fulfill(
        body='<button onclick="window.clicked=true">统一认证登录</button>', content_type="text/html; charset=utf-8"))
    school_page.goto("https://tls.ccsut.cn/admin/home")
    assert not login.continue_school_login(school_page)
    assert school_page.evaluate("!window.clicked")


def test_continue_school_login_never_uses_ordinary_login(school_page):
    school_page.route("https://tls.ccsut.cn/**", lambda route: route.fulfill(
        body='<button onclick="window.clicked=true">登录</button>', content_type="text/html; charset=utf-8"))
    school_page.goto("https://tls.ccsut.cn/admin/login")
    assert not login.continue_school_login(school_page)
    assert school_page.evaluate("!window.clicked")


def test_page_error_detects_bridge_captcha_is_wrong():
    class EmptyLocator:
        def all_text_contents(self):
            return []

    class Page:
        def locator(self, sel):
            return EmptyLocator()
        def evaluate(self, expr):
            return "Captcha is wrong."

    assert login.page_error(Page()) == "验证码错误"



@pytest.mark.parametrize("visible,portal,popup", [(False, False, False), (True, False, False), (False, True, False), (False, False, True)])
def test_login_run_recovers_gateway_and_waits_for_navigation(school_page, monkeypatch, tmp_path, visible, portal, popup):
    from types import SimpleNamespace

    from playwright import sync_api

    page = school_page
    context = page.context
    requests, exported = [], []
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    gateway = "https://tls.ccsut.cn/admin/login"
    html = """<meta charset="utf-8"><button onclick="document.querySelector('#sso').hidden=false">统一认证</button>
        <button id="sso" hidden onclick="setTimeout(() => location.href='/admin/home', 1100)">统一认证登录</button>"""

    if popup:
        html = html.replace("location.href='/admin/home'", "window.open('/admin/home', '_blank')")

    def route_school(route):
        requests.append(route.request.url)
        if route.request.url == login.SCHOOL_HOME and portal and requests.count(login.SCHOOL_HOME) == 1:
            route.fulfill(body="<script>location.href='https://zts.ccsut.cn/portal/shortcut.html'</script>", content_type="text/html")
        elif urlsplit(route.request.url).hostname == "zts.ccsut.cn":
            route.fulfill(body="campus portal", content_type="text/html")
        elif route.request.url in (entry, login.SCHOOL_HOME):
            route.fulfill(body="<script>location.href='/admin/login'</script>", content_type="text/html")
        elif route.request.url == gateway:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")
        else:
            route.fulfill(body='<input id="xm"><div class="list_sslct"></div>', content_type="text/html")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    def export(*args):
        exported.append(args[1].url)
        login._commands.put(("stop", ""))

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=export))
    timeout = threading.Timer(8, lambda: login._commands.put(("stop", "")))
    timeout.start()
    try:
        login.run("job", visible=visible)
    finally:
        timeout.cancel()
    assert exported == ["https://tls.ccsut.cn/admin/home"], (requests, login.status())
    assert requests.count(entry) == 0
    assert requests.count(login.SCHOOL_HOME) == (2 if portal else 1)
    assert login.status()["state"] == ("connected" if visible else "stopped")


@pytest.mark.parametrize("account", ["student-id", "1380013800", "138001380000", "23800138000"])
def test_sms_account_requires_phone_number(account):
    with pytest.raises(AcademicError):
        login.save_credentials(account)


def test_prepare_uses_sms_tab_and_form(school_page):
    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#sms').hidden=false">验证码登录</button>
        <form><input formcontrolname="username"><input formcontrolname="password"></form>
        <form id="sms" hidden><input formcontrolname="username"><input formcontrolname="code"></form>"""
    school_page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
    school_page.goto("https://auth.ccsut.cn/backstage/cas/login")
    assert login.prepare(school_page, "13800138000")
    assert login.sms_form(school_page).locator('input[formcontrolname="username"]').input_value() == "13800138000"
    assert school_page.locator('input[formcontrolname="password"]').input_value() == ""


def test_generic_school_rejection_is_reported():
    class Locator:
        def all_text_contents(self):
            return ["Login Failed."]
    class Page:
        def locator(self, selector):
            return Locator()
        def evaluate(self, expression):
            return "Login Failed."
    assert "学校拒绝" in login.page_error(Page())


class SessionContext:
    def __init__(self):
        self.restored = []
    def cookies(self):
        return [{"name": "session", "value": "private-session", "domain": "auth.ccsut.cn", "path": "/", "expires": -1},
                {"name": "other", "value": "unrelated", "domain": "example.com", "path": "/"}]
    def add_cookies(self, cookies):
        self.restored = cookies


def test_session_cookies_survive_stop_and_restart_encrypted():
    old = SessionContext()
    login.save_browser_session(old)
    assert b"private-session" not in login.BROWSER_SESSION.read_bytes()
    restored = SessionContext()
    login.restore_browser_session(restored)
    assert restored.restored == [old.cookies()[0]]
    login.delete_credentials()
    assert not login.BROWSER_SESSION.exists()


def test_changed_key_does_not_restore_session_cookies(monkeypatch):
    monkeypatch.setenv("ACADEMIC_CREDENTIAL_SECRET", "x" * 40)
    context = SessionContext()
    login.save_browser_session(context)
    monkeypatch.setenv("ACADEMIC_CREDENTIAL_SECRET", "different-" + "y" * 40)
    login.restore_browser_session(context)
    assert context.restored == []


def test_portal_redirect_loop_ends_without_reopening_timetable(school_page, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    requests = []
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    portal = "https://zts.ccsut.cn/portal/shortcut.html"
    def route_school(route):
        requests.append(route.request.url)
        if route.request.url == portal:
            body = "campus portal"
        else:
            body = f"<script>location.href='{portal}'</script>"
        route.fulfill(body=body, content_type="text/html")
    context.route("**/*", route_school)
    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry))
    timeout = threading.Timer(8, lambda: login._commands.put(("stop", "")))
    timeout.start()
    try:
        login.run("job")
    finally:
        timeout.cancel()
    assert login.status()["state"] == "needs_login"
    assert requests.count(entry) == 0
    assert requests.count(login.SCHOOL_HOME) == 4


@pytest.mark.parametrize("dashboard", ["iframe", "logout"])
def test_home_session_is_validated_through_timetable(school_page, monkeypatch, tmp_path, dashboard):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    requests, exported = [], []
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    def route_school(route):
        requests.append(route.request.url)
        home = ('<a href="/admin/caslogout">退出</a>' if dashboard == "logout" else
                '<script>setTimeout(() => { const frame=document.createElement("iframe"); document.body.appendChild(frame); }, 900)</script>')
        body = '<input id="xm"><div class="list_sslct"></div>' if route.request.url == entry else home
        route.fulfill(body=body, content_type="text/html")
    context.route("**/*", route_school)
    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
    def export(*args):
        exported.append(args[1].url)
        login._commands.put(("stop", ""))
    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=export))
    timeout = threading.Timer(8, lambda: login._commands.put(("stop", "")))
    timeout.start()
    try:
        login.run("job")
    finally:
        timeout.cancel()
    assert requests == [login.SCHOOL_HOME, entry]
    assert exported == [entry]


def test_restart_restores_only_enabled_maintenance(monkeypatch):
    starts = []
    monkeypatch.setattr(login, "start", lambda **kwargs: starts.append(kwargs))
    login.resume()
    assert starts == []
    login.save_maintenance(enabled=True)
    login.resume()
    assert starts == [{"automatic": True, "method": "sms"}]
    login.stop()
    login.resume()
    assert starts == [{"automatic": True, "method": "sms"}]


def test_service_shutdown_preserves_opt_in_but_manual_stop_disables_it():
    login.save_maintenance(enabled=True, last_verified_at="2026-10-09T14:00:00+00:00")
    login.shutdown()
    assert login.status()["maintenance_enabled"]
    assert login.status()["last_verified_at"] == "2026-10-09T14:00:00+00:00"
    login.stop()
    assert not login.status()["maintenance_enabled"]


def test_transient_failures_back_off_and_stop_interrupts_retry(monkeypatch):
    delays = []
    states = []
    class StopEvent:
        stopped = False
        def is_set(self):
            return self.stopped
        def wait(self, delay):
            delays.append(delay)
            states.append(login.status()["state"])
            assert login.status()["next_retry_at"]
            self.stopped = len(delays) == 6
            return self.stopped
    monkeypatch.setattr(login, "_stop_event", StopEvent())
    monkeypatch.setattr(login, "run", lambda *a, **kw: login.update("error", "网络超时", error_type="TimeoutError"))
    login.supervise("job")
    assert delays == [30, 60, 120, 240, 300, 300]
    assert states == ["retrying"] * 6
    assert login.status()["state"] == "stopped"
    assert login.status()["next_retry_at"] is None


def test_human_login_is_not_automatically_retried(monkeypatch):
    calls = []
    def run(*args, **kwargs):
        calls.append(True)
        login.update("needs_login", "需要验证码")
    monkeypatch.setattr(login, "run", run)
    login.supervise("job")
    assert calls == [True]
    assert login.status()["state"] == "needs_login"


def test_visible_login_hands_off_to_headless_in_same_supervisor(monkeypatch):
    modes = []
    def run(job, visible=False):
        modes.append(visible)
        if visible:
            return "handoff"
        login.update("needs_login", "需要登录")
    monkeypatch.setattr(login, "run", run)
    login.supervise("job", visible=True)
    assert modes == [True, False]


def test_start_does_not_create_second_maintenance_thread(monkeypatch):
    login.save_credentials("13800138000")
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(threading, "Thread", lambda *a, **kw: pytest.fail("must not launch second worker"))
    assert login.start()["running"]


def test_resume_reports_missing_credentials_without_disabling_opt_in():
    login.save_maintenance(enabled=True)
    login.resume()
    assert login.status()["state"] == "needs_login"
    assert login.status()["maintenance_enabled"]


def test_delete_credentials_cancels_restart_recovery():
    login.save_credentials("13800138000")
    login.save_maintenance(enabled=True)
    login.delete_credentials()
    assert not login.status()["maintenance_enabled"]


def test_stalled_school_gateway_recovers_once_then_reports_timeout(school_page, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from playwright import sync_api
    context = school_page.context
    requests = []
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    def route_school(route):
        requests.append(route.request.url)
        route.fulfill(body="<html>Loading...</html>", content_type="text/html")
    context.route("**/*", route_school)
    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry))
    monkeypatch.setattr(login, "GATEWAY_RECOVERY_SECONDS", 0.1)
    monkeypatch.setattr(login, "GATEWAY_TIMEOUT_SECONDS", 1.2)
    monkeypatch.setattr(login, "capture_login_page", lambda page: None)
    login.run("job")
    assert requests == [login.SCHOOL_HOME, entry]
    assert login.status()["state"] == "error"
    assert login.status()["error_type"] == "gateway_timeout"


def test_gateway_timeout_retries_until_recovered_without_manual_alert(monkeypatch):
    events, delays = [], []
    login.save_maintenance(enabled=True)
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    class StopEvent:
        def is_set(self):
            return False
        def wait(self, delay):
            delays.append(delay)
            return False
    monkeypatch.setattr(login, "_stop_event", StopEvent())
    def run(*args, **kwargs):
        if not delays:
            login.update("error", "页面超时", error_type="gateway_timeout")
        else:
            login.update("connected", "恢复成功")
    monkeypatch.setattr(login, "run", run)
    login.supervise("job")
    assert delays == [30]
    assert events == ["maintenance_error", "connected"]


def test_persistent_maintenance_failure_creates_one_monitoring_incident(monkeypatch):
    events = []
    login.save_maintenance(enabled=True)
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    login.update("retrying", "重试", retry_attempt=5)
    assert events == []
    login.update("retrying", "重试", retry_attempt=6)
    assert events == ["maintenance_error"]

def test_course_selection_redirect_navigates_to_timetable(school_page, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    requests, exported = [], []
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    xk_page = "https://tls.ccsut.cn/frontend/views/student/xkPage/index.html"

    def route_school(route):
        requests.append(route.request.url)
        if route.request.url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{xk_page}'</script>", content_type="text/html")
        elif route.request.url == xk_page:
            route.fulfill(body="<html><body>选课列表</body></html>", content_type="text/html; charset=utf-8")
        else:
            route.fulfill(body='<input id="xm"><div class="list_sslct"></div>', content_type="text/html")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    def export(*args):
        exported.append(args[1].url)
        login._commands.put(("stop", ""))

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {})
    monkeypatch.setattr(login, "LANDING_SETTLE_SECONDS", 0.1)
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=export))
    timeout = threading.Timer(8, lambda: login._commands.put(("stop", "")))
    timeout.start()
    try:
        login.run("job")
    finally:
        timeout.cancel()
    assert requests == [login.SCHOOL_HOME, xk_page, entry]
    assert exported == [entry]


def test_intercepted_timetable_falls_back_to_http_verification(school_page, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    context.add_cookies([{"name": "username", "value": "13800138000", "domain": "tls.ccsut.cn", "path": "/"}])
    requests, exported = [], []
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    xk_page = "https://tls.ccsut.cn/frontend/views/student/xkPage/index.html"

    def route_school(route):
        requests.append(route.request.url)
        if route.request.url in (login.SCHOOL_HOME, entry):
            route.fulfill(body=f"<script>location.href='{xk_page}'</script>", content_type="text/html")
        else:
            route.fulfill(body="<html><body>强制选课/评教页面</body></html>", content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    def export(*args):
        exported.append(args[1].url)
        login._commands.put(("stop", ""))

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {"account": "13800138000"})
    monkeypatch.setattr(login, "LANDING_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=export))
    timeout = threading.Timer(8, lambda: login._commands.put(("stop", "")))
    timeout.start()
    try:
        login.run("job")
    finally:
        timeout.cancel()
    assert exported == [xk_page]
    assert requests.count(entry) == login.MAX_TIMETABLE_REDIRECTS



def test_changing_phone_clears_all_previous_session_state(monkeypatch):
    login.save_credentials("13800138000")
    login.BROWSER_SESSION.write_bytes(b"old-session")
    login.PROFILE.mkdir()
    (login.PROFILE / "cookies").write_text("old-cookies")
    from app.services import academic
    academic.CONFIG_FILE.write_bytes(b"old-connection")
    login.save_credentials("13900139000")
    assert not login.BROWSER_SESSION.exists()
    assert not login.PROFILE.exists()
    assert not academic.CONFIG_FILE.exists()
    assert login.credentials()["account"] == "13900139000"
    monkeypatch.setenv("CCSUT_COOKIE", "username=old-account")
    with pytest.raises(AcademicError):
        academic.connection_headers()
    academic.save_connection("username=new-account", "test-agent")
    assert academic.connection_headers()["Cookie"] == "username=new-account"


def test_deleting_phone_also_clears_browser_profile():
    login.save_credentials("13800138000")
    login.PROFILE.mkdir()
    (login.PROFILE / "cookies").write_text("old-cookies")
    login.delete_credentials()
    assert not login.PROFILE.exists()


def test_changing_phone_clears_persisted_and_visible_verified_time():
    login.save_credentials("13800138000")
    login.save_maintenance(last_verified_at="2026-10-01T00:00:00+00:00")
    login._state["last_verified_at"] = "2026-10-01T00:00:00+00:00"
    login.save_credentials("13900139000")
    assert login.maintenance_settings().get("last_verified_at") is None
    assert login.status()["last_verified_at"] is None


@pytest.mark.parametrize("error", ["验证码错误", "验证码不正确", "验证码不能为空"])
def test_incorrect_code_allows_resubmission_without_resending(monkeypatch, error):
    monkeypatch.setattr(login, "_thread", Running())
    resend_after = time.monotonic() + 60
    login._state.update(job_id="job", state="submitting", resend_after=resend_after)
    login.report_login_error(error)
    assert login.status()["state"] == "waiting_code"
    assert "重新输入" in login.status()["message"]
    assert login._state["resend_after"] == resend_after
    login.command("submit_code", "job", "654321")
    assert login._commands.get_nowait() == ("submit_code", "654321")


@pytest.mark.parametrize("error", ["验证码已过期", "验证码过期", "请先获取验证码"])
def test_expired_code_requires_new_code(monkeypatch, error):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="submitting")
    login.report_login_error(error)
    assert login.status()["state"] == "ready_for_code"
    with pytest.raises(AcademicError):
        login.command("submit_code", "job", "654321")


@pytest.mark.parametrize("automatic", [False, True])
def test_code_retry_does_not_create_mail_incident(monkeypatch, automatic):
    events = []
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    monkeypatch.setattr(login, "_thread", Running())
    login.save_maintenance(enabled=True, last_verified_at="2026-10-09T14:00:00+00:00")
    login._state.update(job_id="job", state="waiting_code", automatic=automatic)
    login.command("submit_code", "job", "wrong")
    login.report_login_error("验证码错误")
    login.command("submit_code", "job", "correct")
    login.report_login_error("验证码已过期")
    assert events == []


def test_manual_login_does_not_send_relogin_mail(monkeypatch):
    events = []
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    login.save_maintenance(enabled=True, last_verified_at="2026-10-09T14:00:00+00:00")
    login.update("ready_for_code", "手动登录")
    login.update("waiting_code", "输入验证码")
    assert events == []


def test_run_wrong_then_correct_code_waits_for_new_response(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    html = '''<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('form').hidden=false">验证码登录</button>
        <form hidden onsubmit="event.preventDefault();
        const wrong=this.querySelector('[formcontrolname=code]').value==='wrong';
        setTimeout(() => location.href=wrong ? '/backstage/cas/login?failed=1' : 'ENTRY', 1400)">
        <input formcontrolname="username"><input formcontrolname="code">
        <button type="button" onclick="this.textContent=\'60秒后重新获取\'">获取验证码</button><button type="submit">登录</button></form>'''.replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif url == entry:
            route.fulfill(body='<input id="xm"><div class="list_sslct"></div>', content_type="text/html")
        else:
            error = "<script>window.bridgeData={errors:['Captcha is wrong.']}</script>" if "failed=1" in url else ""
            route.fulfill(body=html+error, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states, messages, events = [], [], []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        messages.append(message)
        if state == "ready_for_code":
            login._commands.put(("send_code", ""))
        elif state == "waiting_code":
            code = "wrong" if states.count("waiting_code") == 1 else "correct"
            login.command("submit_code", "job", code)
        elif state == "connected":
            login._commands.put(("stop", ""))

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "13800138000"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=lambda *a: None))
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(login, "update", update)
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    login._state.update(job_id="job", state="starting")
    login.save_maintenance(enabled=True, last_verified_at="2026-10-09T14:00:00+00:00")
    timer = threading.Timer(15, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()
    assert states.count("submitting") == 2, (states, messages)
    assert states.count("waiting_code") == 2, (states, messages)
    assert "connected" in states, (states, messages)
    assert "needs_login" not in events


@pytest.mark.parametrize("visible_error", [False, True])
def test_submission_ignores_old_errors_until_new_response(school_page, visible_error):
    from types import SimpleNamespace

    page = school_page
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    body = "<script>window.bridgeData={errors:['Captcha is wrong.']}</script>"
    if visible_error:
        body += '<div role="alert">验证码错误</div>'
    page.route("https://auth.ccsut.cn/**", lambda route: route.fulfill(body=body, content_type="text/html; charset=utf-8"))
    page.goto(auth)
    attempt = login.LoginSubmission(page)
    try:
        assert not attempt.error()
        attempt._finished(SimpleNamespace(method="POST", url=auth))
        assert not attempt.error()
        page.goto(auth+"?new-error=1")
        assert attempt.error() == "验证码错误"
    finally:
        attempt.close()



def test_successful_manual_login_restores_automatic_alerts(monkeypatch):
    from types import SimpleNamespace

    events = []
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    monkeypatch.setattr(login, "save_browser_session", lambda context: None)
    login.save_maintenance(enabled=True)
    login._state.update(automatic=False, user_interacting=True)
    worker = SimpleNamespace(export_verified=lambda *args: None)
    login._verify_and_mark_connected(None, None, worker, "13800138000")
    login.update("ready_for_code", "会话失效需要重新登录")
    assert events == ["connected", "needs_login"]


@pytest.mark.parametrize("raw", ["null", "{}", "[]", "[[1.1,0]]", "[[true,0]]", "[[0,0,0]]", "[[NaN,0]]", "[[0,Infinity]]"])
def test_manual_gesture_rejects_invalid_coordinates(raw):
    with pytest.raises(AcademicError) as error:
        login.validate_gesture(raw)
    assert error.value.status == 422


def test_manual_gesture_requires_current_challenge_and_job(monkeypatch):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="waiting_qr")
    with pytest.raises(AcademicError):
        login.command("interact", "job", "[[0.1,0.2]]")
    login._state["state"] = "security_verification"
    with pytest.raises(AcademicError):
        login.command("interact", "old-job", "[[0.1,0.2]]")
    login.command("interact", "job", "[[0.1,0.2],[0.4,0.2]]")
    assert login._commands.get_nowait() == ("interact", "[[0.1,0.2],[0.4,0.2]]")


def test_login_method_commands_do_not_trigger_sms(monkeypatch):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="ready_for_code", resend_after=time.monotonic()+60)
    login.command("switch_wechat", "job")
    assert login._commands.get_nowait() == ("switch_wechat", "")
    login._state["state"] = "waiting_qr"
    with pytest.raises(AcademicError):
        login.command("send_code", "job")
    login.command("refresh_qr", "job")
    assert login._commands.get_nowait() == ("refresh_qr", "")


def test_sms_confirmation_requires_school_countdown(school_page):
    school_page.set_content('<form><input formcontrolname="code"><button>获取验证码</button></form>')
    assert not login.sms_sent(school_page)
    school_page.locator("button").evaluate("(e) => e.textContent = '重新获取验证码'")
    assert not login.sms_sent(school_page)
    school_page.locator("button").evaluate("(e) => e.textContent = '59s后重新获取'")
    assert login.sms_sent(school_page)
    school_page.locator("button").evaluate("(e) => e.textContent = '获取验证码'")
    assert not login.sms_sent(school_page)


def test_qr_login_captures_current_school_code_without_sms(school_page):
    pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6YgAAAABJRU5ErkJggg=="
    school_page.route("https://auth.ccsut.cn/**", lambda route: route.fulfill(
        body=f'<button role="tab">扫码登录</button><img alt="打开微信，扫码登录" width="160" height="160" src="data:image/png;base64,{pixel}">',
        content_type="text/html; charset=utf-8"))
    school_page.goto("https://auth.ccsut.cn/backstage/cas/login")
    login._state.update(job_id="qr-job", state="starting", login_method="wechat")
    assert login.select_login(school_page, "")
    assert login.status()["state"] == "waiting_qr"
    assert login.status()["frame_job"] == "qr-job"
    assert (login.DIRECTORY / "login-interaction.png").is_file()
    assert not login._commands.qsize()


def test_interaction_capture_hides_inputs_but_keeps_puzzle(school_page, monkeypatch):
    school_page.route("https://auth.ccsut.cn/**", lambda route: route.fulfill(
        body='<input value="private"><canvas width="100" height="100"></canvas><div>安全验证</div>',
        content_type="text/html; charset=utf-8"))
    school_page.goto("https://auth.ccsut.cn/backstage/cas/login")
    original = school_page.screenshot
    def screenshot(**kwargs):
        assert school_page.locator("input").evaluate("(e)=>getComputedStyle(e).visibility") == "hidden"
        assert school_page.locator("canvas").evaluate("(e)=>getComputedStyle(e).visibility") == "visible"
        return original(**kwargs)
    monkeypatch.setattr(school_page, "screenshot", screenshot)
    assert login.security_visible(school_page)
    assert login.capture_interaction(school_page)
    assert school_page.locator("input").evaluate("(e)=>getComputedStyle(e).visibility") == "visible"


def test_frame_endpoint_rejects_old_job_and_completed_login(monkeypatch):
    from fastapi import HTTPException

    from app.routers.academic import school_login_frame
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="new", frame_job="new", state="waiting_qr")
    with pytest.raises(HTTPException) as error:
        school_login_frame(job_id="old", admin={})
    assert error.value.status_code == 409
    login._state["state"] = "connected"
    with pytest.raises(HTTPException):
        school_login_frame(job_id="new", admin={})


def test_run_qr_login_reaches_verified_connection_without_sms(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    entry = "https://tls.ccsut.cn/admin/jwxtgld/kbcx/xskblist"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6YgAAAABJRU5ErkJggg=="
    html = f"""<meta charset="utf-8"><button role="tab"
        onclick="setTimeout(()=>location.href='{entry}',1600)">扫码登录</button>
        <img alt="打开微信，扫码登录" width="160" height="160" src="data:image/png;base64,{pixel}">"""
    context = school_page.context

    def route_school(route):
        if route.request.url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif route.request.url == entry:
            route.fulfill(body='<input id="xm"><div class="list_sslct"></div>', content_type="text/html")
        else:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")
    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states = []
    original = login.update

    def update(state, message, **details):
        original(state, message, **details)
        states.append(state)
        if state == "connected":
            login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "13800138000"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=lambda *a: None))
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="wechat")
    timer = threading.Timer(12, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()
    assert "waiting_qr" in states, states
    assert "connected" in states, states
    assert not set(states) & {"ready_for_code", "sending_code", "waiting_code", "submitting"}


def test_realtime_pointer_coalesces_moves_preserving_down_up(monkeypatch):
    import json

    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="security_verification")
    for event in [{"type": "down", "x": 0.1, "y": 0.3},
                  *({"type": "move", "x": n/100, "y": 0.3} for n in range(20, 60)),
                  {"type": "up", "x": 0.6, "y": 0.3}]:
        login.command("pointer", "job", json.dumps(event))
    assert login._state["state"] == "security_verification"
    events = [json.loads(login._commands.get_nowait()[1]) for _ in range(login._commands.qsize())]
    assert [event["type"] for event in events] == ["down", "move", "up"]
    assert events[1]["x"] == 0.59


@pytest.mark.parametrize("raw", ['{}', '{"type":"click","x":0,"y":0}', '{"type":"down","x":2,"y":0}'])
def test_realtime_pointer_rejects_invalid_events(raw):
    with pytest.raises(AcademicError):
        login.validate_pointer(raw)


@pytest.mark.parametrize("state", ["sms_unconfirmed", "sending_code"])
def test_received_sms_can_be_submitted_when_send_result_is_unconfirmed(monkeypatch, state):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state=state)
    login.command("submit_code", "job", "123456")
    assert login._commands.get_nowait() == ("submit_code", "123456")
    assert login._state["state"] == "processing"


def test_full_command_queue_preserves_recoverable_state(monkeypatch):
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(login, "_commands", queue.Queue(maxsize=1))
    login._commands.put(("pointer", '{"type":"move","x":0.1,"y":0.2}'))
    login._state.update(job_id="job", state="waiting_code")
    with pytest.raises(AcademicError) as error:
        login.command("submit_code", "job", "123456")
    assert error.value.status == 429
    assert login._state["state"] == "waiting_code"
    assert "last_activity" not in login._state


@pytest.mark.parametrize("state", ["waiting_code", "sending_code", "connected"])
def test_final_mouse_release_is_harmless_after_challenge_completes(monkeypatch, state):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state=state)
    login.command("pointer", "job", '{"type":"up","x":0.4,"y":0.2}')
    assert login._state["state"] == state
    assert login._commands.empty()


def test_only_accepted_actions_extend_login_activity(monkeypatch):
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="waiting_code")
    with pytest.raises(AcademicError):
        login.command("submit_code", "old", "123456")
    assert "last_activity" not in login._state
    login.command("submit_code", "job", "123456")
    assert login._state["last_activity"] > 0
    assert "last_activity" not in login.status()


def test_automatic_resume_remembers_selected_login_method(monkeypatch):
    login.save_maintenance(enabled=True, login_method="wechat")
    calls = []
    monkeypatch.setattr(login, "start", lambda **kw: calls.append(kw))
    login.resume()
    assert calls == [{"automatic": True, "method": "wechat"}]


def test_automatic_resume_falls_back_to_sms_for_unknown_method(monkeypatch):
    login.save_maintenance(enabled=True, login_method="unknown")
    calls = []
    monkeypatch.setattr(login, "start", lambda **kw: calls.append(kw))
    login.resume()
    assert calls == [{"automatic": True, "method": "sms"}]


def test_automatic_qr_recovery_sends_mail_only_when_not_interacting(monkeypatch):
    events = []
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    login.save_maintenance(enabled=True, last_verified_at="2026-10-09T14:00:00+00:00")
    login._state.update(automatic=True, user_interacting=True)
    login.update("waiting_qr", "人工切换到扫码")
    assert events == []
    login._state.update(automatic=True, user_interacting=False)
    login.update("waiting_qr", "自动恢复进入扫码")
    assert events == ["needs_login"]


def test_pointer_cancel_returns_to_origin_before_release(school_page, monkeypatch):
    import json
    from types import SimpleNamespace

    from playwright import sync_api

    auth = "https://auth.ccsut.cn/backstage/cas/login"
    context = school_page.context
    context.route("**/*", lambda route: route.fulfill(
        body=(f"<script>location.href='{auth}'</script>" if route.request.url == login.SCHOOL_HOME
              else '<meta charset="utf-8"><div>安全验证</div>'),
        content_type="text/html; charset=utf-8"))

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    size = school_page.viewport_size
    mouse_log = []
    original_move = school_page.mouse.move
    original_down = school_page.mouse.down
    original_up = school_page.mouse.up

    def tracked_move(x, y):
        mouse_log.append(("move", round(x), round(y)))
        return original_move(x, y)

    def tracked_down():
        mouse_log.append(("down",))
        return original_down()

    def tracked_up():
        mouse_log.append(("up",))
        res = original_up()
        login._stop_event.set()
        return res

    monkeypatch.setattr(school_page.mouse, "move", tracked_move)
    monkeypatch.setattr(school_page.mouse, "down", tracked_down)
    monkeypatch.setattr(school_page.mouse, "up", tracked_up)

    captures = []
    original_capture = login.capture_interaction
    def tracked_capture(page, qr=False):
        captures.append(time.monotonic())
        return original_capture(page, qr=qr)

    monkeypatch.setattr(login, "capture_interaction", tracked_capture)
    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "13800138000"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY="https://tls.ccsut.cn/entry"))
    login._state.update(job_id="job", state="security_verification", login_method="sms")
    for event in [{"type": "down", "x": 0.2, "y": 0.5},
                  {"type": "move", "x": 0.6, "y": 0.5},
                  {"type": "cancel", "x": 0.6, "y": 0.5}]:
        login._commands.put(("pointer", json.dumps(event)))
    timer = threading.Timer(12, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    origin_xy = (round(0.2 * size["width"]), round(0.5 * size["height"]))
    drag_xy = (round(0.6 * size["width"]), round(0.5 * size["height"]))
    assert mouse_log == [
        ("move", *origin_xy),
        ("down",),
        ("move", *drag_xy),
        ("move", *origin_xy),
        ("up",),
    ]
    assert len(captures) <= 2


def test_qr_capture_prefers_two_code_panel_including_status_prompts(school_page):
    from PIL import Image

    pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6YgAAAABJRU5ErkJggg=="
    school_page.route("https://auth.ccsut.cn/**", lambda route: route.fulfill(
        body=f'''<meta charset="utf-8"><div class="two-code" style="width:220px;height:260px;background:#fff">
            <img alt="打开微信，扫码登录" width="160" height="160" src="data:image/png;base64,{pixel}">
            <div id="msg2"><p>二维码已失效</p></div>
        </div>''',
        content_type="text/html; charset=utf-8"))
    school_page.goto("https://auth.ccsut.cn/backstage/cas/login")
    login._state.update(job_id="qr-job", state="waiting_qr")
    assert login.capture_interaction(school_page, qr=True)
    shot = login.DIRECTORY / "login-interaction.png"
    with Image.open(shot) as captured:
        assert captured.size == (220, 260)
    school_page.locator('img[alt="打开微信，扫码登录"]').evaluate("(e) => { e.style.display = 'none'; }")
    assert login.capture_interaction(school_page, qr=True)
    assert shot.is_file()


def test_slider_capture_clips_tianai_captcha_as_jpeg_and_maps_pointer_coords(school_page):
    from io import BytesIO

    from PIL import Image

    school_page.route("https://auth.ccsut.cn/**", lambda route: route.fulfill(
        body='<meta charset="utf-8"><div id="tianai-captcha" style="position:fixed;left:400px;top:200px;width:320px;height:260px;background:#fff"><span>拖动滑块完成拼图</span></div>',
        content_type="text/html; charset=utf-8"))
    school_page.goto("https://auth.ccsut.cn/backstage/cas/login")
    login._state.update(job_id="slider-job", state="security_verification")
    assert login.capture_interaction(school_page, qr=False)
    data, media_type, version = login.current_frame()
    assert media_type == "image/jpeg"
    assert version
    with Image.open(BytesIO(data)) as captured:
        assert captured.format == "JPEG"
        assert captured.size == (352, 292)
    assert login._pointer_coords(school_page, 0.5, 0.5) == (560.0, 330.0)
    assert login.current_frame(after=version) == (None, "", version)
    assert "frame_box" not in login.status()


def test_student_denied_home_switches_immediately_to_student_timetable(school_page, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    requests, exported = [], []
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"

    def route_school(route):
        requests.append(route.request.url)
        if route.request.url == entry:
            route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            route.fulfill(status=400, body="Student Access Denied", content_type="text/plain")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    def export(*args):
        exported.append(args[1].url)
        login._commands.put(("stop", ""))

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "PROFILE", tmp_path / "managed-browser-profile")
    monkeypatch.setattr(login, "credentials", lambda: {})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=export))
    timeout = threading.Timer(8, lambda: login._commands.put(("stop", "")))
    timeout.start()
    try:
        login.run("job")
    finally:
        timeout.cancel()
    assert requests == [login.SCHOOL_HOME, entry]
    assert exported == [entry]


def test_save_credentials_supports_student_id_and_encrypted_password():
    login.save_credentials("2023123456", "MySecret!123")
    raw = login.CREDENTIALS.read_bytes()
    assert b"2023123456" not in raw
    assert b"MySecret!123" not in raw
    assert login.credentials() == {"account": "2023123456", "password": "MySecret!123"}
    result = login.status()
    assert result["saved"] is True
    assert result["account"] == "2023123456"
    assert result["has_password"] is True
    assert "password" not in result
    assert "MySecret!123" not in str(result)

    # Blank password on the same account preserves existing password.
    login.save_credentials("2023123456", "")
    assert login.credentials() == {"account": "2023123456", "password": "MySecret!123"}

    # Switching to another student ID without a password does not carry over the old password.
    with pytest.raises(AcademicError):
        login.save_credentials("2023999999", "")

    # Clearing password on a phone number removes password while keeping phone.
    login.save_credentials("13800138000", "PhonePass!1")
    assert login.status()["has_password"] is True
    login.save_credentials("13800138000", "", clear_password=True)
    assert login.credentials() == {"account": "13800138000"}
    assert login.status()["has_password"] is False


def test_start_sms_requires_phone_when_student_id_saved(monkeypatch):
    login.save_credentials("2023123456", "MySecret!123")
    with pytest.raises(AcademicError) as error:
        login.start(method="sms")
    assert error.value.status == 422

    login.save_maintenance(enabled=True, login_method="password")
    calls = []
    monkeypatch.setattr(login, "start", lambda **kw: calls.append(kw))
    login.resume()
    assert calls == [{"automatic": True, "method": "password"}]


def test_submit_password_validation_and_mail_alerts(monkeypatch):
    events = []
    monkeypatch.setattr(login.academic_mail, "connection_event", events.append)
    login.save_credentials("13800138000")
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(job_id="job", state="waiting_password", login_method="password")

    with pytest.raises(AcademicError) as error:
        login.command("submit_password", "job", "")
    assert error.value.status == 422

    # Preserves exact characters (no .strip()) and never leaks into status().
    login.command("submit_password", "job", " pass!123 ")
    assert login._commands.get_nowait() == ("submit_password", " pass!123 ")
    assert "pass!123" not in str(login.status())

    # Automatic recovery failure triggers mail alert; manual interaction does not.
    login.save_maintenance(enabled=True, last_verified_at="2026-10-09T14:00:00+00:00")
    login._state.update(automatic=True, user_interacting=True)
    login.report_login_error("账号或密码错误", method="password")
    assert login.status()["state"] == "waiting_password"
    assert events == []
    login._state.update(automatic=True, user_interacting=False)
    login.report_login_error("账号或密码错误", method="password")
    assert events == ["needs_login"]


def test_router_models_accept_password_login():
    from app.routers.academic import SchoolCredentialsIn, SchoolLoginCommandIn, SchoolLoginStartIn

    creds = SchoolCredentialsIn(account="2023123456", password="secret")
    assert creds.account == "2023123456" and creds.password == "secret"
    start_in = SchoolLoginStartIn(method="password")
    assert start_in.method == "password"
    cmd_switch = SchoolLoginCommandIn(job_id="job", action="switch_password")
    assert cmd_switch.action == "switch_password"
    cmd_submit = SchoolLoginCommandIn(job_id="job", action="submit_password", code="secret")
    assert cmd_submit.action == "submit_password"


def test_prepare_password_uses_password_tab_and_never_fills_other_origin(school_page):
    class OtherPage:
        url = "https://example.com/login"
        def get_by_role(self, *args, **kwargs):
            pytest.fail("must not touch unknown origin")

    assert not login.prepare_password(OtherPage(), "2023123456")

    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false;document.querySelector('#sms').hidden=true">密码登录</button>
        <button role="tab" onclick="document.querySelector('#sms').hidden=false;document.querySelector('#pwd').hidden=true">验证码登录</button>
        <form id="pwd" hidden><input formcontrolname="username"><input formcontrolname="password" type="password"><button type="submit">登录</button></form>
        <form id="sms"><input formcontrolname="username"><input formcontrolname="code"><button type="submit">登录</button></form>"""
    school_page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
    school_page.goto("https://auth.ccsut.cn/backstage/cas/login")
    assert login.prepare_password(school_page, "2023123456")
    assert login.password_form(school_page).locator('input[formcontrolname="username"]').input_value() == "2023123456"
    assert school_page.locator('#sms input[formcontrolname="username"]').input_value() == ""


def test_run_password_login_auto_submits_and_connects_without_captcha(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false">密码登录</button>
        <form id="pwd" hidden onsubmit="event.preventDefault();
            const u=this.querySelector('[formcontrolname=username]').value;
            const p=this.querySelector('[formcontrolname=password]').value;
            setTimeout(() => location.href=(u==='2023123456' && p==='correct-pass') ? 'ENTRY' : '/backstage/cas/login?failed=1', 200)">
            <input formcontrolname="username">
            <input formcontrolname="password" type="password">
            <button type="submit">登录</button>
        </form>""".replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif url == entry:
            route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states = []
    exported = []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        if state == "connected":
            login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "2023123456", "password": "correct-pass"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(
        ENTRY=entry, export_verified=lambda ctx, pg, expected: exported.append(expected)))
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="password")
    timer = threading.Timer(12, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    assert "submitting" in states, states
    assert "connected" in states, states
    assert exported == ["2023123456"]
    assert not set(states) & {"ready_for_code", "sending_code", "waiting_code", "waiting_qr", "waiting_password"}


def test_run_password_login_wrong_password_stops_auto_retry_and_accepts_manual_retry(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false">密码登录</button>
        <form id="pwd" hidden onsubmit="event.preventDefault();
            const p=this.querySelector('[formcontrolname=password]').value;
            setTimeout(() => location.href=(p==='good-pass') ? 'ENTRY' : '/backstage/cas/login?failed=1', 400)">
            <input formcontrolname="username">
            <input formcontrolname="password" type="password">
            <button type="submit">登录</button>
        </form>""".replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif url == entry:
            route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            err = "<script>window.bridgeData={errors:['Username or Password is invalid.']}</script>" if "failed=1" in url else ""
            route.fulfill(body=html + err, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states = []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        if state == "waiting_password" and states.count("waiting_password") == 1:
            login.command("submit_password", "job", "good-pass")
        elif state == "connected":
            login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "2023123456", "password": "wrong-pass"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=lambda *a: None))
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="password")
    timer = threading.Timer(15, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    assert states.count("submitting") == 2, states
    assert states.count("waiting_password") == 1, states
    assert "connected" in states, states


def test_run_switch_to_password_without_saved_password_and_submit(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false;document.querySelector('#sms').hidden=true">密码登录</button>
        <button role="tab" onclick="document.querySelector('#sms').hidden=false;document.querySelector('#pwd').hidden=true">验证码登录</button>
        <form id="pwd" hidden onsubmit="event.preventDefault();
            const p=this.querySelector('[formcontrolname=password]').value;
            setTimeout(() => location.href=(p==='one-time-pass') ? 'ENTRY' : '/backstage/cas/login?failed=1', 200)">
            <input formcontrolname="username">
            <input formcontrolname="password" type="password">
            <button type="submit">登录</button>
        </form>
        <form id="sms" hidden><input formcontrolname="username"><input formcontrolname="code"></form>""".replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif url == entry:
            route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states = []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        if state == "ready_for_code" and states.count("ready_for_code") == 1:
            login.command("switch_password", "job")
        elif state == "waiting_password" and states.count("waiting_password") == 1:
            login.command("submit_password", "job", "one-time-pass")
        elif state == "connected":
            login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "13800138000"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=lambda *a: None))
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="sms")
    timer = threading.Timer(15, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    assert "ready_for_code" in states, states
    assert "waiting_password" in states, states
    assert "connected" in states, states


def test_trigger_recheck_wakes_connected_session_with_cooldown(monkeypatch):
    # Not running or not connected -> no-op.
    assert login.trigger_recheck() is False
    monkeypatch.setattr(login, "_thread", Running())
    login._state.update(state="waiting_password")
    assert login.trigger_recheck() is False

    # Connected -> queues one recheck, then respects cooldown.
    login._state.update(state="connected")
    assert login.trigger_recheck() is True
    assert login._commands.get_nowait() == ("recheck", "")
    assert login.trigger_recheck() is False


def test_run_password_auto_relogins_immediately_on_disconnect_recheck(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    expired = {"flag": False}
    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false">密码登录</button>
        <form id="pwd" hidden onsubmit="event.preventDefault();
            const p=this.querySelector('[formcontrolname=password]').value;
            setTimeout(() => location.href=(p==='good-pass') ? 'ENTRY?relogged=1' : '/backstage/cas/login?failed=1', 150)">
            <input formcontrolname="username">
            <input formcontrolname="password" type="password">
            <button type="submit">登录</button>
        </form>""".replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{entry}'</script>", content_type="text/html")
        elif url.startswith(entry):
            if expired["flag"] and "relogged=1" not in url:
                route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
            else:
                route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states = []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        if state == "connected":
            if states.count("connected") == 1:
                expired["flag"] = True
                assert login.trigger_recheck() is True
            else:
                login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "2023123456", "password": "good-pass"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=lambda *a: None))
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="password")
    timer = threading.Timer(15, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    assert states.count("connected") == 2, states
    assert "checking" in states, states
    assert "submitting" in states, states
    assert "needs_login" not in states, states


def test_run_password_stale_cookie_expiry_recovers_once_without_looping(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    logged_in = {"ok": False}
    html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false">密码登录</button>
        <form id="pwd" hidden onsubmit="event.preventDefault();
            setTimeout(() => location.href='ENTRY?fresh=1', 150)">
            <input formcontrolname="username">
            <input formcontrolname="password" type="password">
            <button type="submit">登录</button>
        </form>""".replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            if not logged_in["ok"]:
                logged_in["ok"] = True
                route.fulfill(body=f"<script>location.href='{entry}'</script>", content_type="text/html")
            else:
                route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif url.startswith(entry):
            route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    verify_calls = []

    def export_verified(ctx, pg, expected):
        verify_calls.append(pg.url)
        if "fresh=1" not in pg.url:
            raise AcademicError("connection_expired", "expired", 409)

    states = []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        if state == "connected":
            login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "2023123456", "password": "good-pass"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=export_verified))
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="password")
    timer = threading.Timer(15, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    assert "recovering" in states, states
    assert "submitting" in states, states
    assert "connected" in states, states
    assert len(verify_calls) == 2


def test_run_password_relogin_via_admin_login_gateway_after_initial_password_login(school_page, monkeypatch):
    from types import SimpleNamespace

    from playwright import sync_api

    context = school_page.context
    entry = "https://tls.ccsut.cn/admin/xsd/pkgl/xskb/queryKbForXsd"
    gateway = "https://tls.ccsut.cn/admin/login"
    auth = "https://auth.ccsut.cn/backstage/cas/login"
    session = {"expired": False}
    gateway_html = f'<meta charset="utf-8"><button onclick="location.href=\'{auth}\'">统一认证登录</button>'
    auth_html = """<meta charset="utf-8">
        <button role="tab" onclick="document.querySelector('#pwd').hidden=false">密码登录</button>
        <form id="pwd" hidden onsubmit="event.preventDefault();
            setTimeout(() => location.href='ENTRY?ok=1', 150)">
            <input formcontrolname="username">
            <input formcontrolname="password" type="password">
            <button type="submit">登录</button>
        </form>""".replace("ENTRY", entry)

    def route_school(route):
        url = route.request.url
        if url == login.SCHOOL_HOME:
            route.fulfill(body=f"<script>location.href='{auth}'</script>", content_type="text/html")
        elif url == gateway:
            route.fulfill(body=gateway_html, content_type="text/html; charset=utf-8")
        elif url.startswith(entry):
            if session["expired"] and "ok=1" not in url:
                route.fulfill(body=f"<script>location.href='{gateway}'</script>", content_type="text/html")
            else:
                route.fulfill(body='<input id="xnxq"><input id="xhid">', content_type="text/html")
        else:
            route.fulfill(body=auth_html, content_type="text/html; charset=utf-8")

    context.route("**/*", route_school)

    class Engine:
        chromium = SimpleNamespace(launch_persistent_context=lambda *a, **kw: context)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    states = []
    original_update = login.update

    def update(state, message, **details):
        original_update(state, message, **details)
        states.append(state)
        if state == "connected":
            if states.count("connected") == 1:
                session["expired"] = True
                assert login.trigger_recheck() is True
            else:
                login._stop_event.set()

    monkeypatch.setattr(sync_api, "sync_playwright", Engine)
    monkeypatch.setattr(login, "credentials", lambda: {"account": "2023123456", "password": "good-pass"})
    monkeypatch.setattr(login, "school_module", lambda: SimpleNamespace(ENTRY=entry, export_verified=lambda *a: None))
    monkeypatch.setattr(login, "_thread", Running())
    monkeypatch.setattr(login, "update", update)
    login._state.update(job_id="job", state="starting", login_method="password")
    timer = threading.Timer(15, login._stop_event.set)
    timer.start()
    try:
        login.run("job")
    finally:
        timer.cancel()

    assert states.count("connected") == 2, states
    assert states.count("submitting") == 2, states
    assert "continuing" in states, states
    assert "waiting_password" not in states, states
