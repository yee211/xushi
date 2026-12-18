"""Browser checks for the administrator school login choices."""
import json
from pathlib import Path

import pytest


@pytest.mark.parametrize("sms_state", ["waiting_code", "sms_unconfirmed", "sending_code"])
def test_admin_can_switch_scan_and_complete_manual_sms_verification(tmp_path, sms_state):
    playwright = pytest.importorskip("playwright.sync_api")
    admin = Path(__file__).parents[1] / "admin"
    source = (admin / "admin.js").read_text(encoding="utf-8")
    function = source[source.index("async function loadAcademicConnection()"):source.index("let academicSyncTimer")]
    current = {"state": "ready_for_code", "message": "请选择登录方式", "saved": True,
               "account": "13800138000", "running": True, "maintenance_enabled": True,
               "job_id": "job", "login_method": "sms", "diagnostic": False}
    actions = []
    submit_attempts = []

    def route_api(route):
        path = route.request.url.split("admin.test")[-1]
        if path.startswith("/api/admin/academic/login/frame"):
            route.fulfill(body='<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="640" height="360" fill="#eee"/><text x="40" y="160">School verification frame</text></svg>', content_type="image/svg+xml")
            return
        if path.endswith("/academic/connection"):
            result = {"connected": False, "message": "请登录", "browser": {}, "grades": []}
        elif path.endswith("/academic/mail"):
            result = {}
        elif path.endswith("/login/command"):
            payload = route.request.post_data_json
            actions.append(payload)
            action = payload["action"]
            if action == "switch_wechat" or action == "refresh_qr":
                current.update(state="waiting_qr", login_method="wechat", frame_version=str(len(actions)))
            elif action == "switch_sms":
                current.update(state="ready_for_code", login_method="sms")
            elif action == "send_code":
                current.update(state="security_verification", frame_version=str(len(actions)))
            elif action == "submit_code":
                submit_attempts.append(payload["code"])
                if len(submit_attempts) == 1:
                    route.fulfill(body='{"detail":"temporary failure"}', status=503, content_type="application/json")
                    return
                current.update(state="submitting")
            elif action == "pointer":
                event = json.loads(payload["code"])
                assert all(0 <= event[key] <= 1 for key in ("x", "y"))
                if event["type"] == "up":
                    current.update(state=sms_state, resend_seconds=58)
            result = current
        else:
            result = current
        route.fulfill(body=json.dumps(result), content_type="application/json")

    with playwright.sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.route("https://admin.test/**", route_api)
        page.goto("https://admin.test/")
        page.set_content('<meta charset="utf-8"><main id="academicPage"></main>')
        page.add_style_tag(path=str(admin / "admin.css"))
        prefix = """
        const $ = id => document.getElementById(id);
        const state = {page: 'academic', token: 'test'};
        const esc = s => String(s || '').replace(/[&<>"]/g, '');
        const timeText = s => s || '-';
        const toast = () => {};
        let academicLoginTimer; let academicLoginCleanup = () => {};
        async function api(path, options={}) {
          const r=await fetch('/api/admin'+path,{...options,headers:{'Content-Type':'application/json'}});
          if (!r.ok) throw new Error('请求失败');
          return r.json();
        }
        """
        page.add_script_tag(content=prefix+function)
        page.evaluate("loadAcademicConnection()")
        assert not page.locator("#schoolCodePanel").is_hidden()
        page.locator("#schoolLoginMethod").select_option("wechat")
        page.wait_for_function("document.querySelector('#schoolInteractionImage').src.startsWith('blob:')")
        assert page.locator("#schoolCodePanel").is_hidden()
        assert page.locator("#schoolRefreshQr").is_visible()
        assert [item["action"] for item in actions] == ["switch_wechat"]
        page.locator("#schoolRefreshQr").click()
        page.wait_for_timeout(100)
        page.locator("#schoolLoginMethod").select_option("sms")
        page.wait_for_function("!document.querySelector('#schoolCodePanel').hidden")
        page.locator("#schoolSendCode").click()
        page.wait_for_function("!document.querySelector('#schoolInteraction').hidden && document.querySelector('#schoolRefreshQr').hidden")
        image = page.locator("#schoolInteractionImage")
        image.scroll_into_view_if_needed()
        page.wait_for_function("document.querySelector('#schoolInteractionImage').complete")
        rect = image.bounding_box()
        page.mouse.move(rect["x"]+rect["width"]*.1, rect["y"]+rect["height"]*.5)
        page.mouse.down()
        page.wait_for_timeout(100)
        assert json.loads(actions[-1]["code"])["type"] == "down"
        page.mouse.move(rect["x"]+rect["width"]*.6, rect["y"]+rect["height"]*.5, steps=12)
        page.wait_for_timeout(200)
        assert json.loads(actions[-1]["code"])["type"] == "move"
        page.mouse.up()
        page.wait_for_function("!document.querySelector('#schoolCodeForm button').disabled")
        assert page.locator("#schoolSendCode").is_disabled()
        assert page.locator("#schoolInteraction").is_hidden()
        assert page.locator("#schoolLoginError").inner_text() == ""
        assert [item["action"] for item in actions[:4]] == ["switch_wechat", "refresh_qr", "switch_sms", "send_code"]
        pointers = [json.loads(item["code"])["type"] for item in actions[4:]]
        assert pointers[0] == "down" and pointers[-1] == "up" and "move" in pointers
        before = len(actions)
        page.locator("#schoolCodeForm").evaluate("(e)=>e.dispatchEvent(new Event('submit',{cancelable:true}))")
        assert len(actions) == before
        page.locator("#schoolCode").fill("123456")
        page.locator("#schoolCodeForm").evaluate("(e)=>{e.dispatchEvent(new Event('submit',{cancelable:true}));e.dispatchEvent(new Event('submit',{cancelable:true}));}")
        page.wait_for_function("document.querySelector('#schoolLoginError').textContent === '请求失败'")
        assert submit_attempts == ["123456"]
        assert page.locator("#schoolCode").input_value() == "123456"
        assert page.locator("#schoolCodeForm button").is_enabled()
        page.locator("#schoolCodeForm button").click()
        page.wait_for_function("document.querySelector('#schoolCode').value === ''")
        assert submit_attempts == ["123456", "123456"]
        page.screenshot(path=str(tmp_path / "school-login-sms.png"), full_page=True)
        browser.close()


def test_frame_failure_does_not_show_raw_error_and_keeps_method_selection():
    playwright = pytest.importorskip("playwright.sync_api")
    admin = Path(__file__).parents[1] / "admin"
    source = (admin / "admin.js").read_text(encoding="utf-8")
    function = source[source.index("async function loadAcademicConnection()"):source.index("let academicSyncTimer")]
    current = {"state": "security_verification", "message": "请拖动滑块", "saved": True,
               "account": "13800138000", "running": True, "maintenance_enabled": True,
               "job_id": "job", "login_method": "sms", "diagnostic": False, "frame_version": "v1"}
    frame_ok = False

    def route_api(route):
        path = route.request.url.split("admin.test")[-1]
        if path.startswith("/api/admin/academic/login/frame"):
            if not frame_ok:
                route.abort("timedout")
            else:
                route.fulfill(body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="320" height="180" fill="#eee"/></svg>', content_type="image/svg+xml")
            return
        if path.endswith("/academic/connection"):
            result = {"connected": False, "message": "请登录", "browser": {}, "grades": []}
        elif path.endswith("/academic/mail"):
            result = {}
        elif path.endswith("/login/command"):
            payload = route.request.post_data_json
            if payload["action"] == "switch_wechat":
                current.update(state="processing", login_method="sms")
            result = current
        else:
            result = current
        route.fulfill(body=json.dumps(result), content_type="application/json")

    with playwright.sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.route("https://admin.test/**", route_api)
        page.goto("https://admin.test/")
        page.set_content('<meta charset="utf-8"><main id="academicPage"></main>')
        prefix = """
        const $ = id => document.getElementById(id);
        const state = {page: 'academic', token: 'test'};
        const esc = s => String(s || '').replace(/[&<>"]/g, '');
        const timeText = s => s || '-';
        const toast = () => {};
        let academicLoginTimer; let academicLoginCleanup = () => {};
        async function api(path, options={}) {
          const r=await fetch('/api/admin'+path,{...options,headers:{'Content-Type':'application/json'}});
          if (!r.ok) throw new Error('请求失败');
          return r.json();
        }
        """
        page.add_script_tag(content=prefix + function)
        page.evaluate("loadAcademicConnection()")
        page.wait_for_function("document.querySelector('#schoolGestureStatus').textContent === '验证画面加载失败，正在重试'")
        assert page.locator("#schoolLoginError").inner_text() == ""
        assert page.locator("#schoolLoginStatus").inner_text().startswith("请拖动滑块")
        assert page.locator("#schoolLoginMethod").is_enabled()

        frame_ok = True
        page.wait_for_function("document.querySelector('#schoolInteractionImage').src.startsWith('blob:')")
        assert page.locator("#schoolGestureStatus").inner_text() == ""

        page.locator("#schoolLoginMethod").select_option("wechat")
        page.wait_for_function("document.querySelector('#schoolMaintenanceTag').textContent === '正在登录'")
        assert page.locator("#schoolLoginMethod").input_value() == "wechat"
        browser.close()


def test_admin_can_save_password_credentials_and_use_password_login():
    playwright = pytest.importorskip("playwright.sync_api")
    admin = Path(__file__).parents[1] / "admin"
    source = (admin / "admin.js").read_text(encoding="utf-8")
    function = source[source.index("async function loadAcademicConnection()"):source.index("let academicSyncTimer")]
    current = {"state": "not_started", "message": "尚未启动学校登录", "saved": False, "has_password": False,
               "account": "", "running": False, "maintenance_enabled": False,
               "job_id": "", "login_method": "sms", "diagnostic": False}
    saved_payloads = []
    commands = []

    def route_api(route):
        path = route.request.url.split("admin.test")[-1]
        if path.endswith("/academic/connection"):
            result = {"connected": False, "message": "请登录", "browser": {}, "grades": []}
        elif path.endswith("/academic/mail"):
            result = {}
        elif path.endswith("/login/credentials"):
            payload = route.request.post_data_json
            saved_payloads.append(payload)
            current.update(saved=True, account=payload["account"], has_password=bool(payload.get("password")))
            result = current
        elif path.endswith("/login/start"):
            payload = route.request.post_data_json
            commands.append({"start": payload["method"]})
            current.update(running=True, job_id="pwd-job", state="waiting_password",
                           login_method=payload["method"], message="请输入学校登录密码")
            result = current
        elif path.endswith("/login/command"):
            payload = route.request.post_data_json
            commands.append(payload)
            if payload["action"] == "submit_password":
                current.update(state="submitting", message="正在验证账号密码")
            result = current
        else:
            result = current
        route.fulfill(body=json.dumps(result), content_type="application/json")

    with playwright.sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.route("https://admin.test/**", route_api)
        page.goto("https://admin.test/")
        page.set_content('<meta charset="utf-8"><main id="academicPage"></main>')
        prefix = """
        const $ = id => document.getElementById(id);
        const state = {page: 'academic', token: 'test'};
        const esc = s => String(s || '').replace(/[&<>"]/g, '');
        const timeText = s => s || '-';
        const toast = () => {};
        let academicLoginTimer; let academicLoginCleanup = () => {};
        async function api(path, options={}) {
          const r=await fetch('/api/admin'+path,{...options,headers:{'Content-Type':'application/json'}});
          if (!r.ok) throw new Error('请求失败');
          return r.json();
        }
        """
        page.add_script_tag(content=prefix + function)
        page.evaluate("loadAcademicConnection()")

        page.locator("#schoolAccount").fill("2023123456")
        page.locator("#schoolPassword").fill("Secret!234")
        page.locator("#schoolCredentialsForm button[type=submit]").click()
        page.wait_for_function("document.querySelector('#schoolCredentialsSummary').textContent.includes('账号与密码已加密保存')")
        assert saved_payloads == [{"account": "2023123456", "password": "Secret!234", "clear_password": False}]
        assert page.locator("#schoolPassword").input_value() == ""
        assert page.locator("#schoolLoginMethod").input_value() == "password"
        assert not page.locator("#schoolClearPasswordRow").is_hidden()

        page.locator("#schoolLoginStart").click()
        page.wait_for_function("!document.querySelector('#schoolPasswordPanel').hidden")
        assert page.locator("#schoolCodePanel").is_hidden()
        assert commands == [{"start": "password"}]

        page.locator("#schoolOneTimePassword").fill("Updated!567")
        page.locator("#schoolPasswordForm button[type=submit]").click()
        page.wait_for_function("document.querySelector('#schoolOneTimePassword').value === ''")
        assert commands[-1] == {"job_id": "pwd-job", "action": "submit_password", "code": "Updated!567"}
        browser.close()
