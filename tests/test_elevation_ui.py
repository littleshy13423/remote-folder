"""Exercise both elevation methods in the desktop UI with a simulated SSH API."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


def test_elevation_ui():
    static = Path(__file__).resolve().parents[1] / "static"
    session = {"id": "demo", "name": "Test server", "host": "test.local", "username": "user",
               "port": 22, "connected": True, "sudo": False, "elevationMethod": None}
    requests = []
    allow_sudo = False

    def respond(route):
        url = urlsplit(route.request.url)
        if url.path == "/":
            route.fulfill(path=static / "index.html", content_type="text/html")
        elif url.path.startswith("/static/"):
            route.fulfill(path=static / Path(url.path).name)
        elif url.path == "/api/sessions":
            route.fulfill(json=[session])
        elif url.path.endswith("/list"):
            path = parse_qs(url.query).get("path", ["/home/user"])[0]
            if path == "/private" and not session["sudo"]:
                route.fulfill(status=403, json={"error": "没有权限", "permissionDenied": True})
            else:
                entries = [] if path == "/private" else [{"name": "private", "path": "/private", "isDir": True}]
                route.fulfill(json={"path": path, "parent": "/", "entries": entries})
        elif url.path.endswith("/sudo"):
            payload = route.request.post_data_json
            requests.append(payload)
            if payload.get("method") == "sudo" and not allow_sudo:
                route.fulfill(status=401, json={"error": "当前账号不能使用 sudo", "sudoPassword": True})
                return
            session.update(sudo=payload["enable"], elevationMethod=payload.get("method"))
            route.fulfill(json={"ok": True, "sudo": session["sudo"], "elevationMethod": session["elevationMethod"]})
        elif url.path.endswith("/notices"):
            route.fulfill(json={"notices": []})
        elif url.path.endswith("/stats"):
            route.fulfill(json={
                "supported": True,
                "cpu": 12,
                "memory": {"used": 2147483648, "total": 8589934592, "percent": 25},
            })
        else:
            route.fulfill(json={})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.route("http://remote-folder.test/**", respond)
        page.goto("http://remote-folder.test/")
        page.get_by_text("Test server", exact=True).click()
        toolbar = page.locator("#sudo-btn")
        method = page.get_by_label("提权方式")
        confirm = page.locator("#modal-ok")

        toolbar.click()
        method.select_option("su")
        page.get_by_label("root 密码", exact=True).fill("temporary")
        page.locator("#modal-cancel").click()
        assert not requests
        expect(page.locator("#modal-form input[type=password]")).to_have_value("")

        page.get_by_text("private", exact=True).dblclick()
        expect(page.locator("#modal-message")).to_contain_text("当前权限不足")
        confirm.click()
        expect(page.locator("#modal-message")).to_contain_text("当前账号不能使用 sudo")
        assert requests == [{"enable": True, "method": "sudo", "password": "", "remember": False}]
        page.get_by_label("当前账号的 sudo 密码").fill("user-secret")
        page.get_by_label("记住 sudo 密码").check()
        method.select_option("su")
        expect(page.get_by_label("记住 sudo 密码")).to_be_hidden()
        root_password = page.get_by_label("root 密码", exact=True)
        expect(root_password).to_have_value("")
        confirm.click()
        assert len(requests) == 1
        root_password.fill("test-root-secret")
        confirm.click()
        expect(toolbar).to_have_text("关闭 su root")
        expect(page.locator("#status")).to_contain_text("su root")
        page.wait_for_function("state.path === '/private'")
        assert requests[-1] == {"enable": True, "method": "su", "password": "test-root-secret", "remember": False}
        toolbar.click()
        expect(toolbar).to_have_text("提升权限")
        page.wait_for_function("state.path === '/home/user'")

        allow_sudo = True
        toolbar.click()
        confirm.click()
        expect(toolbar).to_have_text("关闭 sudo")
        expect(page.locator("#status")).to_contain_text("root（sudo）")
        assert requests[-1] == {"enable": True, "method": "sudo", "password": "", "remember": False}
        expect(page.locator("#cpu-value")).to_have_text("12%")
        expect(page.locator("#mem-value")).to_have_text("2.0 GB / 8.0 GB")
        expect(page.locator("#cpu-spark rect").first).to_be_attached()
        page.locator("#monitor-enabled").uncheck()
        expect(page.locator("#monitor-meters")).to_be_hidden()
        page.locator("#monitor-enabled").check()
        expect(page.locator("#monitor-meters")).to_be_visible()
        expect(page.locator("#cpu-value")).to_have_text("12%")
        browser.close()


def test_multi_select_context_delete():
    static = Path(__file__).resolve().parents[1] / "static"
    session = {"id": "demo", "name": "Test server", "host": "test.local", "username": "user",
               "port": 22, "connected": True, "sudo": False, "elevationMethod": None}
    entries = [
        {"name": "alpha.txt", "path": "/home/user/alpha.txt", "isDir": False, "size": 10},
        {"name": "beta.txt", "path": "/home/user/beta.txt", "isDir": False, "size": 20},
        {"name": "gamma.txt", "path": "/home/user/gamma.txt", "isDir": False, "size": 30},
        {"name": "omega.txt", "path": "/home/user/omega.txt", "isDir": False, "size": 40},
    ]
    deleted_batches = []

    def respond(route):
        url = urlsplit(route.request.url)
        if url.path == "/":
            route.fulfill(path=static / "index.html", content_type="text/html")
        elif url.path.startswith("/static/"):
            route.fulfill(path=static / Path(url.path).name)
        elif url.path == "/api/sessions":
            route.fulfill(json=[session])
        elif url.path.endswith("/list"):
            route.fulfill(json={"path": "/home/user", "parent": "/home", "entries": list(entries)})
        elif url.path.endswith("/delete"):
            payload = route.request.post_data_json
            paths = list(payload.get("paths") or [])
            deleted_batches.append(paths)
            entries[:] = [entry for entry in entries if entry["path"] not in paths]
            route.fulfill(json={"ok": True})
        elif url.path.endswith("/notices"):
            route.fulfill(json={"notices": []})
        elif url.path.endswith("/stats"):
            route.fulfill(json={"supported": False})
        else:
            route.fulfill(json={})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.route("http://remote-folder.test/**", respond)
        page.goto("http://remote-folder.test/")
        page.get_by_text("Test server", exact=True).click()
        expect(page.locator("#rows tr[data-index]")).to_have_count(4)

        # Select alpha, beta, gamma and right-click the first selected row.
        page.get_by_text("alpha.txt", exact=True).click()
        page.get_by_text("gamma.txt", exact=True).click(modifiers=["Shift"])
        expect(page.locator("#rows tr.selected")).to_have_count(3)
        page.get_by_text("alpha.txt", exact=True).click(button="right")

        menu = page.locator("#menu")
        expect(menu).to_be_visible()
        expect(menu.get_by_role("button", name="删除 (3 项)", exact=True)).to_be_visible()
        expect(menu.get_by_role("button", name="下载 (3 项)", exact=True)).to_be_visible()
        expect(menu.get_by_role("button", name="重命名", exact=True)).to_have_count(0)

        menu.get_by_role("button", name="删除 (3 项)", exact=True).click()
        expect(page.locator("#modal-message")).to_contain_text("这 3 项")
        page.locator("#modal-ok").click()

        expect(page.locator("#rows tr[data-index]")).to_have_count(1)
        assert deleted_batches == [["/home/user/alpha.txt", "/home/user/beta.txt", "/home/user/gamma.txt"]]

        # Right-clicking the remaining single row shows single-item menu and deletes it.
        page.get_by_text("omega.txt", exact=True).click(button="right")
        expect(menu.get_by_role("button", name="删除", exact=True)).to_be_visible()
        expect(menu.get_by_role("button", name="重命名", exact=True)).to_be_visible()
        menu.get_by_role("button", name="删除", exact=True).click()
        expect(page.locator("#modal-message")).to_contain_text("「omega.txt」")
        page.locator("#modal-ok").click()
        expect(page.locator("#rows tr[data-index]")).to_have_count(0)
        assert deleted_batches[-1] == ["/home/user/omega.txt"]
        browser.close()


def test_connect_auth_error_feedback():
    static = Path(__file__).resolve().parents[1] / "static"
    sessions = [
        {"id": "rejected", "name": "Rejected key", "host": "test.local", "username": "Liry",
         "port": 22, "auth": "key", "connected": False, "sudo": False, "elevationMethod": None},
        {"id": "encrypted", "name": "Encrypted key", "host": "test.local", "username": "liry",
         "port": 9050, "auth": "key", "connected": False, "sudo": False, "elevationMethod": None},
    ]

    def respond(route):
        url = urlsplit(route.request.url)
        if url.path == "/":
            route.fulfill(path=static / "index.html", content_type="text/html")
        elif url.path.startswith("/static/"):
            route.fulfill(path=static / Path(url.path).name)
        elif url.path == "/api/sessions":
            route.fulfill(json=sessions)
        elif url.path == "/api/sessions/rejected/connect":
            route.fulfill(
                status=401,
                json={"error": "私钥认证失败：服务器拒绝了该私钥，请检查用户名、端口、私钥文件"},
            )
        elif url.path == "/api/sessions/encrypted/connect":
            payload = route.request.post_data_json or {}
            if payload.get("passphrase") == "good-secret":
                sessions[1]["connected"] = True
                route.fulfill(json={"ok": True, "home": "/home/liry"})
            else:
                route.fulfill(
                    status=401,
                    json={"error": "私钥已加密，请输入私钥口令", "authRequired": True, "secretKind": "passphrase"},
                )
        elif url.path.endswith("/list"):
            route.fulfill(json={"path": "/home/liry", "parent": "/", "entries": []})
        elif url.path.endswith("/notices"):
            route.fulfill(json={"notices": []})
        else:
            route.fulfill(json={})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.route("http://remote-folder.test/**", respond)
        page.goto("http://remote-folder.test/")

        # Non-passphrase key rejection must show a toast directly without opening the passphrase dialog.
        page.get_by_text("Rejected key", exact=True).click()
        expect(page.locator("#toasts .toast").last).to_contain_text("私钥认证失败：服务器拒绝了该私钥")
        expect(page.locator("#modal")).to_be_hidden()

        # Encrypted key still opens the passphrase dialog with the server reason shown.
        page.get_by_text("Encrypted key", exact=True).click()
        expect(page.locator("#modal")).to_be_visible()
        expect(page.locator("#modal-title")).to_have_text("私钥口令")
        expect(page.locator("#modal-message")).to_contain_text("私钥已加密，请输入私钥口令")
        page.get_by_label("口令", exact=True).fill("good-secret")
        page.locator("#modal-ok").click()
        expect(page.locator("#modal")).to_be_hidden()
        browser.close()


if __name__ == "__main__":
    test_elevation_ui()
    test_multi_select_context_delete()
    test_connect_auth_error_feedback()
    print("PASS: sudo/su elevation, multi-select delete, and connect auth feedback.")
