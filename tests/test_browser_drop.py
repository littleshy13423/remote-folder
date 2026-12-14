"""Run `python tests/test_browser_drop.py` with Playwright and Chrome installed."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.sftp_stub import SftpStub


@contextmanager
def serve_app():
    # Passing an already bound socket keeps the ephemeral port reserved at startup.
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config('app.main:app', log_level='warning'))
        thread = Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError('The local test server did not start.')
                time.sleep(0.05)
            yield f'http://127.0.0.1:{port}'
        finally:
            server.should_exit = True
            thread.join(timeout=10)


@contextmanager
def verify_upload(page):
    with page.expect_response(lambda response: response.url.endswith('/upload')) as upload:
        yield
    response = upload.value
    result = response.text()
    assert response.ok and json.loads(result.strip().splitlines()[-1]).get('ok'), result
    page.locator('#upload-bar').wait_for(state='hidden')


def drop_paths(page, cdp, paths):
    box = page.locator('#list-wrap').bounding_box()
    assert box, 'The remote file list is not visible.'
    drag = {'items': [], 'files': [str(path) for path in paths], 'dragOperationsMask': 1}
    with verify_upload(page):
        for event in ('dragEnter', 'dragOver', 'drop'):
            cdp.send('Input.dispatchDragEvent', {'type': event, 'data': drag, 'x': box['x'] + 20, 'y': box['y'] + 20})


def choose_from_disk(page, picker, paths):
    with page.expect_file_chooser() as chooser:
        page.locator(picker).click()
    chooser.value.set_files(paths)


def verify_upload_queue(page, source, dest):
    from playwright.sync_api import expect

    names = ['选中.txt', '略过.txt', '追加.bin', '取消.txt', '候选集/子目录/挑选.txt', '候选集/其余.txt']
    files = [source / name for name in names]
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(path.as_posix().encode('utf-8'))
    before = {path.relative_to(dest) for path in dest.rglob('*')}
    queue = page.locator('#queue-list')

    page.locator('#upload').click()
    choose_from_disk(page, '#queue-add-files', [files[3]])
    expect(queue.get_by_role('checkbox')).to_have_count(1)
    page.locator('#modal-cancel').click()
    expect(page.locator('#modal')).to_be_hidden()

    page.locator('#upload').click()
    expect(queue.get_by_role('checkbox')).to_have_count(0)
    choose_from_disk(page, '#queue-add-files', files[:2])  # Two paths in one native chooser action.
    choose_from_disk(page, '#queue-add-files', [files[2]])
    choose_from_disk(page, '#queue-browse-folder', source / '候选集')
    checks = queue.get_by_role('checkbox')
    expect(checks).to_have_count(5)
    expect(queue.locator('input:checked')).to_have_count(3)
    page.locator('#queue-all').click()
    expect(queue.locator('input:checked')).to_have_count(5)
    page.locator('#queue-all').click()
    expect(queue.locator('input:checked')).to_have_count(0)
    expect(page.locator('#modal-ok')).to_be_disabled()
    selected = [files[0], files[2], files[4]]
    for path in selected:
        queue.locator('label').filter(has_text=path.name).get_by_role('checkbox').check()
    with verify_upload(page):
        page.locator('#modal-ok').click()

    actual = {path.relative_to(dest) for path in dest.rglob('*')}
    assert actual == before | {Path(path.name) for path in selected}
    for path in selected:
        assert (dest / path.name).read_bytes() == path.read_bytes(), path.name


def verify_path_bar(page, remote):
    from playwright.sync_api import expect

    parts = ['target', 'deep-ancestor-directory', '中间目录-' + 'a' * 32, 'b' * 35, 'leaf-folder']
    remote.joinpath(*parts).mkdir(parents=True)
    full_path = '/' + '/'.join(parts)
    bar, crumbs, address = page.locator('#address-bar'), page.locator('#crumbs'), page.locator('#address')
    leaf = crumbs.get_by_role('button', name=parts[-1], exact=True)
    ancestor = crumbs.get_by_role('button', name=parts[1], exact=True)

    def type_path(path):
        # Use the blank left padding of the address bar rather than a breadcrumb.
        bar.click(position={'x': 2, 'y': 10})
        expect(address).to_be_focused()
        address.fill(path)
        address.press('Enter')
        expect(address).to_be_hidden()

    type_path(full_path)
    expect(leaf).to_be_visible()
    list_requests = []

    def record_listing(request):
        if request.url.split('?', 1)[0].endswith('/list'):
            list_requests.append(request.url)

    page.on('request', record_listing)
    try:
        for segment in (ancestor, leaf):
            # A real dblclick sends a first click before the second click/dblclick.
            segment.dblclick(delay=80)
            expect(address).to_be_focused()
            expect(address).to_have_value(full_path)
            page.wait_for_function("""() => { const el = document.querySelector('#address');
                return el.selectionStart === 0 && el.selectionEnd === el.value.length; }""")
            address.fill('/target')
            address.press('Escape')
            expect(address).to_be_hidden()
            expect(leaf).to_be_visible()
        # Let the single-click grace period elapse before checking for a stray request.
        page.wait_for_timeout(750)
        assert not list_requests, f'Double-click or Escape unexpectedly navigated: {list_requests}'

        with page.expect_response(lambda response: response.url.split('?', 1)[0].endswith('/list')) as listing:
            leaf.click()
        assert listing.value.json()['path'] == full_path
        expect(address).to_be_hidden()
        ancestor.click()
        expect(crumbs.get_by_role('button').last).to_have_text(parts[1])
        expect(address).to_be_hidden()
        expect(page.locator('#rows tr').filter(has_text=parts[2])).to_be_visible()
        type_path(full_path)
        expect(leaf).to_be_visible()
        target = crumbs.get_by_role('button', name='target', exact=True)
        target.focus()
        target.press('Enter')
        expect(crumbs.get_by_role('button').last).to_have_text('target')
        expect(page.locator('#rows tr').filter(has_text=parts[1])).to_be_visible()
    finally:
        page.remove_listener('request', record_listing)


def verify_folder_sizes(page, remote):
    from playwright.sync_api import expect
    from app import transfer

    # Use the uploaded files and the same loopback SFTP server as the drop test.
    requests = []

    def record_size(request):
        url = urlsplit(request.url)
        if url.path.endswith('/size'):
            requests.append(parse_qs(url.query)['path'][0])

    def name(text):
        return page.locator('#rows').get_by_text(text, exact=True)

    def size(text):
        row = page.locator('#rows tr').filter(has=page.get_by_text(text, exact=True))
        return row.locator('td').nth(1)

    page.on('request', record_size)
    page.locator('#refresh').click()
    expect(size('单 文件.txt')).to_have_text('12 B')
    expect(size('empty root')).to_have_text('—')
    page.wait_for_timeout(650)  # Past the former 450 ms automatic scan delay.
    assert not requests, requests

    calculate = page.locator('#menu').get_by_role('button', name='计算大小')
    name('单 文件.txt').click(button='right')
    expect(calculate).to_have_count(0)
    name('empty root').click(button='right')
    calculate.click()
    expect(size('empty root')).to_have_text('0 B')
    assert set(requests) == {'/target/empty root'}

    requests.clear()
    name('two').click()
    name('资料').click(modifiers=['ControlOrMeta'])
    name('单 文件.txt').click(modifiers=['ControlOrMeta'])
    name('two').click(button='right')
    calculate.click()
    expect(size('资料')).to_have_text('256 B')
    expect(size('two')).to_have_text('134 B')
    expect(page.locator('#rows tr.selected')).to_have_count(3)
    assert set(requests) == {'/target/two', '/target/资料'}

    # Force a yield after each SFTP packet. Nine unfinished directories exceed
    # the eight-reader limit if the UI cycles through them all at once.
    sizes = {f'batch-{i}': 9 - i for i in range(9)}
    for folder, length in sizes.items():
        (remote / folder).mkdir()
        (remote / folder / 'data').write_bytes(bytes(length))
    read_packet = transfer.size_one

    def yield_after_packet(sftp, state, yield_now):
        read_packet(sftp, state, yield_now)
        state['yielded'] = True
        return state

    requests.clear()
    page.locator('#refresh').click()
    expect(name('batch-0')).to_be_visible()
    page.locator('#filter').fill('batch-')
    header = page.locator('th[data-sort="size"]')
    cells = page.locator('#rows tr td:nth-child(2)')
    with patch.object(transfer, 'size_one', yield_after_packet):
        header.click()
        expect(cells).to_have_text([f'{n} B' for n in range(1, 10)], timeout=15000)
    assert set(requests) == {'/target/' + folder for folder in sizes}
    count = len(requests)
    header.click()
    expect(cells).to_have_text([f'{n} B' for n in range(9, 0, -1)])
    page.locator('#filter').clear()
    expect(size('empty root')).to_have_text('—')
    page.locator('#refresh').click()
    expect(size('batch-0')).to_have_text('—')
    page.wait_for_timeout(650)
    assert len(requests) == count, requests
    page.remove_listener('request', record_size)


def test_browser_drop():
    from playwright.sync_api import sync_playwright

    with ExitStack() as stack:
        temp = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {
            'RF_HOME': str(temp / 'settings'), 'RF_SYNC_DISABLE': '1',
            'PYTHON_KEYRING_BACKEND': 'keyring.backends.null.Keyring',
        }))
        local, remote = temp / 'local', temp / 'remote'
        dest = remote / 'target'
        dest.mkdir(parents=True)
        (local / 'empty root').mkdir(parents=True)
        (local / '资料' / 'child' / '空目录').mkdir(parents=True)
        (local / 'two').mkdir()
        (local / '资料' / 'child' / 'zero.txt').touch()
        (local / '资料' / 'child' / 'same.bin').write_bytes(bytes(range(256)))
        (local / 'two' / 'same.bin').write_bytes(b'different')
        (local / '单 文件.txt').write_text('独立文件', encoding='utf-8')
        for index in range(125):  # Chromium returns at most 100 entries per readEntries call.
            (local / 'two' / f'{index}.txt').write_bytes(bytes([index]))

        stub = SftpStub(str(remote))
        stack.callback(stub.close)
        url = stack.enter_context(serve_app())
        client = stack.enter_context(httpx.Client(base_url=url, headers={'X-RF-Request': '1'}, trust_env=False))
        created = client.post('/api/sessions', json={
            'name': 'Drop test', 'host': '127.0.0.1', 'port': stub.port,
            'username': stub.username, 'rememberPassword': False,
        }).raise_for_status()
        session = '/api/sessions/' + created.json()['id']
        client.post(session + '/connect', json={'password': stub.password, 'remember': False}).raise_for_status()
        stack.callback(client.post, session + '/disconnect')

        playwright = stack.enter_context(sync_playwright())
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        stack.callback(browser.close)
        page = browser.new_page()
        page.goto(url)
        page.get_by_text('Drop test', exact=True).click()
        page.locator('#rows tr').filter(has_text='target').dblclick()
        page.locator('#crumbs').get_by_role('button', name='target', exact=True).wait_for()
        cdp = page.context.new_cdp_session(page)
        drop_paths(page, cdp, [local / 'empty root'])
        assert (dest / 'empty root').is_dir() and not any((dest / 'empty root').iterdir())
        drop_paths(page, cdp, [local / '资料', local / 'two', local / '单 文件.txt'])
        assert {p.relative_to(local) for p in local.rglob('*')} == {p.relative_to(dest) for p in dest.rglob('*')}
        for path in local.rglob('*'):
            uploaded = dest / path.relative_to(local)
            assert uploaded.is_dir() == path.is_dir(), path
            if path.is_file():
                assert uploaded.read_bytes() == path.read_bytes(), path
        verify_upload_queue(page, temp / 'picker', dest)
        verify_path_bar(page, remote)
        verify_folder_sizes(page, dest)


if __name__ == '__main__':
    test_browser_drop()
    print('PASS: Chrome verified uploads, path-bar navigation and editing, and on-demand folder sizes.')
