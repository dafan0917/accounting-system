"""Local Ziniao authentication, shop startup and Selenium attachment."""
import csv
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time
import uuid

from urllib.request import ProxyHandler, Request, build_opener


class WorkflowError(RuntimeError):
    pass


class ZIniao:
    def __init__(self, config, password=None):
        self.config = config
        self.password = password
        self.url = f"http://127.0.0.1:{config['port']}"
        self.http = build_opener(ProxyHandler({}))

    def call(self, action, *, auth=True, timeout=None, **fields):
        payload = {"action": action, "requestId": str(uuid.uuid4()), **fields}
        if auth:
            if not self.password:
                raise WorkflowError("缺少紫鸟密码：设置 ZINIAO_PASSWORD 或运行时输入。")
            payload.update(company=self.config['company'], username=self.config['username'],
                           password=self.password)
        try:
            request = Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              headers={"Content-Type": "application/json"})
            with self.http.open(request, timeout=timeout or self.config['api_timeout']) as response:
                result = json.loads(response.read().decode("utf-8-sig"))
        except (OSError, ValueError, UnicodeError):
            raise WorkflowError(f"紫鸟 {action} 通信失败，请检查客户端、本机端口及版本。") from None
        if not isinstance(result, dict) or 'statusCode' not in result:
            raise WorkflowError(f"紫鸟 {action} 返回格式不符合 WebDriver 协议。")
        return result

    def require_success(self, result, action):
        code = str(result.get('statusCode'))
        if code == '0':
            return result
        hints = {
            '-10003': '认证失败：检查 WebDriver 权限、凭据及登录验证配置；不能仅据此判断未开通。',
            '-10013': '需要设备认证，请按紫鸟官方流程完成设备授权后重试。',
            '-10006': '此店铺正在启动，请等待，不要重复调用 startBrowser。',
        }
        # 白名单式错误解释，不把原始返回体（可能含凭据）写入报告。
        raise WorkflowError(f"{action} 返回 {code}：" + hints.get(code, '请联系紫鸟支持核实返回错误。'))

    def reachable(self):
        try:
            with socket.create_connection(('127.0.0.1', self.config['port']), timeout=1):
                return True
        except OSError:
            return False

    def is_client_running(self):
        if os.name != 'nt':
            raise WorkflowError('此项目的客户端启动当前只支持 Windows。')
        output = subprocess.check_output(
            ['tasklist', '/FI', 'IMAGENAME eq ziniao.exe', '/FO', 'CSV', '/NH'],
            creationflags=subprocess.CREATE_NO_WINDOW).decode('mbcs', errors='replace')
        return any(row and row[0].lower() == 'ziniao.exe' for row in csv.reader(io.StringIO(output)))

    def start(self):
        if self.reachable():
            self.require_success(self.call('getRunningInfo', auth=False, timeout=5), 'getRunningInfo')
            return 'attached'
        if self.is_client_running():
            raise WorkflowError('紫鸟已在普通模式运行。请完全退出紫鸟后再运行；程序不会强制关闭其他店铺。')
        executable = Path(self.config['client_path'])
        if not executable.is_file():
            raise WorkflowError('紫鸟客户端路径不存在，请检查 ZINIAO_CLIENT_PATH。')
        child = subprocess.Popen(
            [str(executable), '--run_type=web_driver', '--ipc_type=http',
             f"--port={self.config['port']}"], cwd=executable.parent,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + self.config['startup_timeout']
        while time.monotonic() < deadline:
            if self.reachable():
                self.require_success(self.call('getRunningInfo', auth=False, timeout=5), 'getRunningInfo')
                return 'launched'
            if child.poll() is not None and child.returncode != 0:
                raise WorkflowError(f'紫鸟启动进程退出，退出码 {child.returncode}。')
            time.sleep(1)
        raise WorkflowError('紫鸟启动超时，本地 WebDriver 接口未就绪；检查客户端启动结果及运行模式。')

    def list_shops(self):
        result = self.require_success(self.call('getBrowserList'), 'getBrowserList')
        shops = result.get('browserList')
        if not isinstance(shops, list):
            raise WorkflowError('店铺列表格式异常，无法继续。')
        return shops

    def prepare_core(self):
        deadline = time.monotonic() + self.config['core_timeout']
        while time.monotonic() < deadline:
            result = self.call('updateCore', timeout=min(
                self.config['api_timeout'], max(1, deadline - time.monotonic())))
            if str(result['statusCode']) == '0':
                return
            if str(result['statusCode']) != '-10000':
                self.require_success(result, 'updateCore')
            time.sleep(2)
        raise WorkflowError('内核准备超时，请检查紫鸟下载进度后重试。')

    def open_shop(self, name, shops=None, *, search_scope=''):
        candidates = self.list_shops() if shops is None else shops
        found = [shop for shop in candidates if (shop.get('browserName') or '').strip() == name.strip()]
        if len(found) != 1:
            raise WorkflowError(f'{search_scope}完整店铺名称匹配到 {len(found)} 条，未启动任何店铺。')
        shop = found[0]
        oauth = shop.get('browserOauth')
        if not oauth:
            raise WorkflowError('店铺返回值缺少 browserOauth。')
        # 重复 startBrowser 会重启店铺，因此不自动重试它，也不启动已运行店铺。
        running = self.require_success(self.call('getRunningInfo', auth=False), 'getRunningInfo')
        browsers = running.get('browsers', [])
        if not isinstance(browsers, list):
            raise WorkflowError('运行中店铺列表格式异常。')
        for item in browsers:
            if item.get('browserOauth') == oauth or (
                shop.get('browserId') is not None
                and str(item.get('browserId')) == str(shop['browserId'])):
                if item.get('debuggingPort') and item.get('core_version'):
                    return item
                raise WorkflowError('店铺已运行但缺少连接信息，请关闭该店铺窗口后重试。')
        self.prepare_core()
        result = self.require_success(self.call('startBrowser', browserOauth=oauth,
            isHeadless=False, privacyMode=False, cookieTypeLoad=0, cookieTypeSave=0), 'startBrowser')
        if not result.get('debuggingPort') or not result.get('core_version'):
            raise WorkflowError('店铺已启动，但响应缺少调试端口或内核版本。')
        return result


def attach(config, info, network=False):
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.service import Service
        from selenium.webdriver.support.ui import WebDriverWait
    except ImportError as exc:
        raise WorkflowError("请先安装 requirements-walmart.txt 中的 Selenium") from exc

    major = str(info['core_version']).split('.')[0]
    root = Path(__file__).resolve().parents[1]
    candidates = []
    if config.get('driver_path'):
        candidates.append(Path(config['driver_path']))
    if info.get('browserPath'):
        browser = Path(info['browserPath'])
        candidates.append((browser.parent if browser.suffix.lower() == '.exe' else browser) / 'webdriver.exe')
    candidates.append(root / 'drivers' / major / 'chromedriver.exe')
    driver_path = next((p for p in candidates if p.is_file()), None)
    if driver_path is None:
        raise WorkflowError(f'缺少紫鸟内核 {major} 对应驱动。放入 drivers/{major}/chromedriver.exe，或设置 driver_path。')
    try:
        version = subprocess.check_output([str(driver_path), '--version'], timeout=10,
                                         creationflags=subprocess.CREATE_NO_WINDOW).decode(errors='replace')
    except (OSError, subprocess.SubprocessError):
        raise WorkflowError('无法验证 ChromeDriver 版本。') from None
    match = re.search(r'\b(\d+)\.\d+\.', version)
    if not match or match.group(1) != major:
        raise WorkflowError(f'ChromeDriver 与紫鸟内核 {major} 不匹配，请替换对应驱动。')
    options = webdriver.ChromeOptions()
    options.add_experimental_option('debuggerAddress', f"127.0.0.1:{int(info['debuggingPort'])}")
    if network:
        options.set_capability('goog:loggingPrefs', {'performance': 'ALL'})
    service = Service(str(driver_path), log_output=subprocess.DEVNULL)
    try:
        driver = webdriver.Chrome(service=service, options=options)
        driver.set_page_load_timeout(45)
        handles = WebDriverWait(driver, 15).until(lambda d: d.window_handles)
        driver.switch_to.window(handles[-1])
    except Exception:
        service.stop()
        raise
    return driver, service
