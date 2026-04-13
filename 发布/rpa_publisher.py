"""
RPA 发布模块 - 通过浏览器自动化发布内容到各平台

依赖: pip install playwright Pillow
需要先安装浏览器: playwright install chromium（或使用本机 Chrome，见 RPA_BROWSER_EXECUTABLE）
"""

import os
import re
import time
import logging
import tempfile
from dataclasses import dataclass
from typing import Optional, List, Tuple
from urllib.parse import urlparse

from PIL import Image
import io

from playwright.sync_api import sync_playwright, Browser, Page, BrowserContext, expect

logger = logging.getLogger(__name__)


@dataclass
class PublishResult:
    """发布结果"""
    success: bool
    platform: str
    url: Optional[str] = None
    error: Optional[str] = None
    post_id: Optional[str] = None


class RPAPublisher:
    """RPA 发布器基类，各平台继承此类"""

    PLATFORM_NAME: str = ""
    PUBLISH_URL: str = ""

    _UA = (
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    )

    def __init__(self, headless: bool = False):
        self.headless = headless
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.playwright = None

    def _launch_chromium(self):
        """优先使用本机 Chrome/Edge，其次 Playwright 自带 Chromium。"""
        args = [
            '--disable-blink-features=AutomationControlled',
            '--disable-dev-shm-usage',
        ]
        exe = os.environ.get('RPA_BROWSER_EXECUTABLE', '').strip()
        if exe and os.path.isfile(exe):
            return self.playwright.chromium.launch(
                executable_path=exe, headless=self.headless, args=args
            )
        mac_chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
        if os.path.isfile(mac_chrome):
            try:
                return self.playwright.chromium.launch(
                    executable_path=mac_chrome,
                    headless=self.headless,
                    args=args,
                )
            except Exception as e:
                logger.warning('使用 macOS Chrome 路径启动失败，尝试 channel 方式: %s', e)
        for channel in ('chrome', 'msedge', 'chromium'):
            try:
                return self.playwright.chromium.launch(
                    headless=self.headless, channel=channel, args=args
                )
            except Exception:
                continue
        return self.playwright.chromium.launch(headless=self.headless, args=args)

    def start(self):
        """启动浏览器"""
        self.playwright = sync_playwright().start()
        self.browser = self._launch_chromium()
        self.context = self.browser.new_context(
            viewport={'width': 1280, 'height': 800},
            user_agent=self._UA,
        )
        self.page = self.context.new_page()
        logger.info(f"[{self.PLATFORM_NAME}] 浏览器启动成功")

    def stop(self):
        """关闭浏览器"""
        try:
            if self.page:
                self.page.close()
        except Exception:
            pass
        self.page = None
        try:
            if self.context:
                self.context.close()
        except Exception:
            pass
        self.context = None
        try:
            if self.browser:
                self.browser.close()
        except Exception:
            pass
        self.browser = None
        try:
            if self.playwright:
                self.playwright.stop()
        except Exception:
            pass
        self.playwright = None
        logger.info(f"[{self.PLATFORM_NAME}] 浏览器已关闭")

    def save_session(self, path: str):
        """保存登录状态，下次复用"""
        if self.context:
            self.context.storage_state(path=path)
            logger.info(f"登录状态已保存: {path}")

    def persist_session(self) -> bool:
        """
        将当前浏览器上下文的 Cookie / localStorage 写入子类配置的 session_file。
        在「发布页 401 重新扫码」或「发布成功」后调用，避免下次仍用过期 storage_state。
        """
        path = getattr(self, 'session_file', None)
        if not path or not self.context:
            return False
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            self.save_session(path)
            return True
        except Exception as e:
            logger.warning('persist_session: %s', e)
            return False

    def load_session(self, path: str) -> bool:
        """加载已保存的登录状态"""
        if not os.path.exists(path):
            return False
        try:
            if self.context:
                self.context.close()
        except Exception:
            pass
        self.context = self.browser.new_context(
            viewport={'width': 1280, 'height': 800},
            storage_state=path,
            user_agent=self._UA,
        )
        self.page = self.context.new_page()
        logger.info(f"已加载登录状态: {path}")
        return True

    def ensure_logged_in(self) -> bool:
        """检查是否已登录，子类重写"""
        raise NotImplementedError

    def wait_for_login(self, timeout: int = 180):
        """等待用户扫码登录。

        注意：轮询时会反复调用 ensure_logged_in()。
        子类实现中请勿在每次调用里执行 page.goto()，否则登录页会不断刷新、二维码无法扫描。
        """
        print(f"⏳ 请在打开的浏览器中扫码登录 {self.PLATFORM_NAME}...")
        start = time.time()
        while time.time() - start < timeout:
            if self.ensure_logged_in():
                print(f"✅ 登录成功！")
                return True
            time.sleep(2)
        return False

    def prepare_image(self, image_path: str, max_size_mb: float = 9.5) -> bytes:
        """处理图片，确保符合平台要求（最大 10MB）"""
        img = Image.open(image_path)
        if img.mode in ('RGBA', 'P', 'LA'):
            background = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'P':
                img = img.convert('RGBA')
            background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
            img = background
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        buf = io.BytesIO()
        quality = 95
        img.save(buf, format='JPEG', quality=quality)
        while buf.tell() > max_size_mb * 1024 * 1024 and quality > 60:
            buf = io.BytesIO()
            quality -= 5
            img.save(buf, format='JPEG', quality=quality)
        return buf.getvalue()

    def publish(self, title: str, content: str, images: List[str]) -> PublishResult:
        """发布内容，子类重写"""
        raise NotImplementedError


class XiaohongshuPublisher(RPAPublisher):
    """小红书 RPA 发布器"""

    PLATFORM_NAME = "小红书"
    PUBLISH_URL = "https://creator.xiaohongshu.com/publish/publish"

    def __init__(self, headless: bool = False):
        super().__init__(headless=headless)
        self.session_file = os.path.join(
            os.path.dirname(__file__),
            'sessions', 'xiaohongshu.json'
        )

    @staticmethod
    def _xhs_host_path(url: str) -> Tuple[str, str]:
        try:
            p = urlparse(url or '')
            return (p.hostname or '').lower(), (p.path or '').lower()
        except Exception:
            return '', ''

    @staticmethod
    def _path_suggests_login_gate(path: str) -> bool:
        """路径是否为登录路由（避免误伤 /webLogin 等含 login 子串的路径）。"""
        if not path:
            return False
        p = path.lower()
        if re.search(r'(^|/)login(/|$|[?#])', p):
            return True
        if '/signin' in p:
            return True
        return False

    @classmethod
    def url_looks_like_need_login(cls, url: str) -> bool:
        """
        是否仍停留在「需要登录」的页面。
        不能用简单的 'login' in 整段 URL：查询参数里常出现 login，会误判。
        """
        if not (url or '').strip():
            return True
        host, path = cls._xhs_host_path(url)
        if host and 'xiaohongshu.com' not in host:
            return False
        if 'passport' in host:
            return True
        if cls._path_suggests_login_gate(path):
            return True
        return False

    def _has_xhs_session_cookie(self) -> bool:
        """扫码成功后可能落在 www 等域，但 context 里已有会话 Cookie。"""
        try:
            if not self.context:
                return False
            for c in self.context.cookies():
                dom = (c.get('domain') or '').lower()
                name = (c.get('name') or '').lower()
                if 'xiaohongshu.com' not in dom:
                    continue
                # 登录态常见 Cookie（避免用泛化的 a1/webid，未登录访客也可能有）
                if any(
                    x in name
                    for x in (
                        'web_session',
                        'websectiga',
                        'customer-sso-sid',
                        'xsecappid',
                    )
                ):
                    return True
            return False
        except Exception:
            return False

    def ensure_logged_in(self) -> bool:
        """
        判断当前是否已登录创作者侧。
        仅 creator 主域会 True 会漏判：扫码后常见跳到 www/m 域，导致 wait_for_login 死循环。
        """
        try:
            url = self.page.url or ''
            low = url.strip().lower()
            if not low or low == 'about:blank':
                return False
            if self.url_looks_like_need_login(url):
                return False
            host, path = self._xhs_host_path(url)
            if not host:
                return False
            if host == 'creator.xiaohongshu.com':
                return True
            # 已落在其它小红书域且不像登录页，结合 Cookie 判断（避免 OAuth 跳 www 后永远等不到 True）
            if 'xiaohongshu.com' in host and 'passport' not in host:
                if self._path_suggests_login_gate(path):
                    return False
                if self._has_xhs_session_cookie():
                    return True
            return False
        except Exception:
            return False

    def wait_for_login(self, timeout: int = 180):
        """首次若空白页则打开创作者中心；之后只轮询 URL，不再整页 goto（避免刷二维码）。"""
        print(f"⏳ 请在打开的浏览器中扫码登录 {self.PLATFORM_NAME}...")
        start = time.time()
        try:
            cur = (self.page.url or '').strip().lower()
            if not cur or cur == 'about:blank':
                self.page.goto('https://creator.xiaohongshu.com/', timeout=15000)
                self.page.wait_for_timeout(1200)
        except Exception as e:
            logger.warning('打开创作者中心: %s', e)

        last_log = 0.0
        nudge_done = False
        while time.time() - start < timeout:
            if self.ensure_logged_in():
                print(f"✅ 登录成功！")
                return True

            # 已有会话 Cookie 但停在非 creator 页：轻推一次到创作者首页，便于后续 publish
            try:
                if self._has_xhs_session_cookie() and not nudge_done:
                    host, _ = self._xhs_host_path(self.page.url or '')
                    if host and host != 'creator.xiaohongshu.com' and 'xiaohongshu.com' in host:
                        print(f"   ↪ 检测到会话，正在进入创作者中心…")
                        self.page.goto(
                            'https://creator.xiaohongshu.com/new/home',
                            wait_until='domcontentloaded',
                            timeout=30000,
                        )
                        self.page.wait_for_timeout(1500)
                        nudge_done = True
                        if self.ensure_logged_in():
                            print(f"✅ 登录成功！")
                            return True
            except Exception as e:
                logger.debug('会话跳转: %s', e)

            now = time.time()
            if now - last_log >= 12:
                last_log = now
                try:
                    u = self.page.url
                    ck = self._has_xhs_session_cookie()
                    print(f"   …仍在等待登录 当前URL: {u[:120]}…  sessionCookie≈{ck}")
                except Exception:
                    pass
            time.sleep(2)
        return False

    def _normalize_upload_paths(self, images: List[str]) -> Tuple[List[str], List[str]]:
        """返回 (用于上传的路径列表, 需要删除的临时文件)。"""
        upload_paths: List[str] = []
        tmp_to_remove: List[str] = []
        for p in images:
            ap = os.path.abspath(p)
            if not os.path.isfile(ap):
                continue
            try:
                data = self.prepare_image(ap)
                fd, tmp_path = tempfile.mkstemp(suffix='_xhs.jpg')
                os.close(fd)
                with open(tmp_path, 'wb') as f:
                    f.write(data)
                upload_paths.append(tmp_path)
                tmp_to_remove.append(tmp_path)
            except Exception as e:
                logger.warning('图片转 JPEG 失败，使用原文件: %s (%s)', ap, e)
                upload_paths.append(ap)
        return upload_paths, tmp_to_remove

    def _dismiss_overlays(self):
        """关闭可能出现的引导层、弹窗，避免挡住上传与按钮。"""
        try:
            self.page.keyboard.press('Escape')
            self.page.wait_for_timeout(400)
            self.page.keyboard.press('Escape')
            self.page.wait_for_timeout(300)
        except Exception:
            pass

    def _ensure_graphic_note_tab(self) -> None:
        """
        必须先切到「图文/上传图片」对应面板。
        创作者发布页常见：第 1 个 tab 为视频/默认，第 2 个才是图文上传；不切换则 file input 不对或上传无效。
        """
        self.page.wait_for_timeout(500)

        # 0) 页面结构：<span class="title">上传图文</span>，必须先点此入口（Vue 分段标题）
        try:
            hit = self.page.locator(
                'span.title',
                has_text=re.compile(r'^\s*上传图文\s*$'),
            )
            if hit.count() == 0:
                hit = self.page.locator('span[class="title"]', has_text='上传图文')
            if hit.count() and hit.first.is_visible(timeout=4000):
                try:
                    hit.first.click(timeout=12000)
                except Exception:
                    # 若 span 不接收点击，点可点击父级
                    hit.first.evaluate(
                        """el => {
                            const p = el.closest('[role="tab"], button, .tab, [class*="tab"], [class*="item"]') || el.parentElement;
                            if (p) p.click();
                            else el.click();
                        }"""
                    )
                self.page.wait_for_timeout(2000)
                print('   ✅ 已点击「上传图文」（span.title）')
                return
        except Exception as e:
            logger.debug('span.title 上传图文: %s', e)

        def _tab_label(t) -> str:
            try:
                parts = [
                    (t.inner_text() or '').strip(),
                    (t.get_attribute('aria-label') or '').strip(),
                    (t.get_attribute('title') or '').strip(),
                ]
                return ' '.join(p for p in parts if p)
            except Exception:
                return ''

        # 1) 标准 tablist 内的 role=tab（最可靠）
        try:
            tabs = self.page.get_by_role('tab')
            n = tabs.count()
            if n >= 1:
                # 优先：文案像「图文 / 图片 / 笔记」，且不像「视频 / 直播」
                best_i = -1
                for i in range(n):
                    try:
                        el = tabs.nth(i)
                        if not el.is_visible(timeout=600):
                            continue
                        lab = _tab_label(el)
                        if re.search(r'视频|直播|长视频|小剧场', lab):
                            continue
                        if re.search(r'图|片|文|笔记|照片|上传', lab):
                            best_i = i
                            break
                    except Exception:
                        continue
                if best_i >= 0:
                    tabs.nth(best_i).click(timeout=8000)
                    self.page.wait_for_timeout(2000)
                    print(f"   ✅ 已切换到图文类 tab：{_tab_label(tabs.nth(best_i))[:48]}")
                    return
                # 用户反馈：配图上传常在第 2 个 tab（第 1 个常为视频）
                if n >= 2:
                    tabs.nth(1).click(timeout=8000)
                    self.page.wait_for_timeout(2000)
                    print(f"   ✅ 已切换到第 2 个发布 tab（共 {n} 个，适配图文上传区）")
                    return
                tabs.first.click(timeout=5000)
                self.page.wait_for_timeout(1500)
                print(f"   ✅ 已点击唯一发布 tab")
                return
        except Exception as e:
            logger.debug('role=tab 切换: %s', e)

        # 2) 非标准：横向按钮/分段控件
        try:
            seg = self.page.locator(
                '[role="tablist"] button, .semi-tabs-tab, [class*="tab-item"], [class*="Tabs-tab"]'
            )
            sc = seg.count()
            if sc >= 2:
                seg.nth(1).click(timeout=8000)
                self.page.wait_for_timeout(2000)
                print(f"   ✅ 已点击分段控件第 2 项（共 {sc} 项）")
                return
        except Exception:
            pass

        # 3) 文案回退
        labels = (
            '上传图文',
            '图文笔记',
            '发图文',
            '上传图片',
            '图片笔记',
            '图文',
            '照片',
        )
        for label in labels:
            try:
                tab = self.page.get_by_text(label, exact=False).first
                if tab.is_visible(timeout=900):
                    tab.click(timeout=5000)
                    self.page.wait_for_timeout(1800)
                    print(f"   ✅ 已通过文案点击：{label}")
                    return
            except Exception:
                continue

        try:
            role_tab = self.page.get_by_role('tab', name=re.compile(r'图|片|文|笔记'))
            if role_tab.first.is_visible(timeout=1000):
                role_tab.first.click(timeout=5000)
                self.page.wait_for_timeout(1800)
        except Exception:
            pass

    def _wait_publish_shell(self, timeout_ms: int = 45000) -> bool:
        """等待发布页可交互（文件选择或正文区出现）。"""
        try:
            self.page.wait_for_load_state('domcontentloaded', timeout=timeout_ms)
        except Exception:
            pass
        try:
            self.page.locator('input[type="file"], [contenteditable], [role="textbox"], textarea').first.wait_for(
                state='attached', timeout=timeout_ms
            )
            return True
        except Exception:
            return False

    def _set_input_files_on_note_uploader(self, upload_paths: List[str]) -> bool:
        """
        新版页面上常有多个 file input（视频/封面/图文），第一个往往不是笔记配图。
        优先尝试 accept 含 image 的项，再尝试自后向前的其余项。
        """
        loc_all = self.page.locator('input[type="file"]')
        try:
            n = loc_all.count()
        except Exception:
            n = 0
        order: List[int] = []
        image_idx: List[int] = []
        other_idx: List[int] = []
        for i in range(n):
            try:
                acc = (loc_all.nth(i).get_attribute('accept') or '').lower()
                if 'image' in acc or 'jpeg' in acc or 'png' in acc or 'webp' in acc:
                    image_idx.append(i)
                else:
                    other_idx.append(i)
            except Exception:
                other_idx.append(i)
        order = image_idx + list(reversed(other_idx))
        for i in order:
            try:
                loc_all.nth(i).set_input_files(upload_paths, timeout=120000)
                return True
            except Exception as e:
                logger.debug('set_input_files index=%s: %s', i, e)
                continue
        # 尝试 iframe（少数布局把编辑器放在子 frame）
        for fr in self.page.frames:
            if fr == self.page.main_frame:
                continue
            try:
                fl = fr.locator('input[type="file"]')
                fc = fl.count()
                for i in range(fc - 1, -1, -1):
                    try:
                        fl.nth(i).set_input_files(upload_paths, timeout=120000)
                        return True
                    except Exception:
                        continue
            except Exception:
                continue
        return False

    def _wait_images_processed(self, timeout_ms: int = 90000) -> None:
        """上传后等预览/转码，避免正文填完但发布仍灰显。"""
        self.page.wait_for_timeout(5000)
        deadline = time.time() + timeout_ms / 1000.0
        while time.time() < deadline:
            try:
                busy = self.page.get_by_text(
                    re.compile(r'上传中|处理中|压缩|转码|请稍候|Loading')
                )
                if busy.count() == 0:
                    break
                if not busy.first.is_visible(timeout=400):
                    break
            except Exception:
                break
            time.sleep(0.9)

    def _fill_editor(self, title: str, content: str) -> bool:
        """标题 + 正文：placeholder、textarea、contenteditable、role=textbox。"""
        full = (content or '').strip()
        if title and str(title).strip():
            full = f"{str(title).strip()}\n\n{full}".strip()
        full = full[:9000]
        if not full:
            return True

        # 1) 独立标题框（若有）
        t_short = (title or '')[:80]
        if t_short:
            for pat in (r'标题', r'概括', r'添加标题', r'填写标题'):
                try:
                    ph = self.page.get_by_placeholder(re.compile(pat))
                    if ph.count() and ph.first.is_visible(timeout=600):
                        ph.first.click(timeout=3000)
                        ph.first.fill(t_short)
                        self.page.wait_for_timeout(200)
                        break
                except Exception:
                    continue

        # 长文一次性写入，避免 insert_text 逐字极慢
        if len(full) > 120:
            try:
                done = self.page.evaluate(
                    """t => {
                        const nodes = Array.from(
                            document.querySelectorAll('[contenteditable]:not([contenteditable="false"])')
                        );
                        const el = nodes.length ? nodes[nodes.length - 1] : null;
                        const ta = document.querySelector('textarea:not([readonly])');
                        const target = el || ta;
                        if (!target) return false;
                        target.focus();
                        if ('value' in target) target.value = t;
                        else target.innerText = t;
                        target.dispatchEvent(new Event('input', { bubbles: true }));
                        return true;
                    }""",
                    full,
                )
                if done:
                    return True
            except Exception:
                pass

        body_only = (content or '').strip()[:9000]
        # 2) placeholder 正文 / 描述
        for pat in (r'正文|描述|笔记|想法|说说',):
            try:
                ph = self.page.get_by_placeholder(re.compile(pat))
                if ph.count():
                    el = ph.first
                    el.click(timeout=3000)
                    el.fill(body_only if body_only else full)
                    return True
            except Exception:
                continue

        # 3) role=textbox（ProseMirror 等）
        try:
            tb = self.page.get_by_role('textbox')
            cnt = tb.count()
            if cnt:
                target = tb.last if cnt > 1 else tb.first
                target.click(timeout=3000)
                try:
                    target.fill(full)
                    return True
                except Exception:
                    self.page.keyboard.insert_text(full)
                    return True
        except Exception:
            pass

        # 4) contenteditable / textarea
        selectors = [
            'div[contenteditable="true"]',
            '[contenteditable="true"]',
            '[contenteditable]',
            'textarea',
        ]
        for sel in selectors:
            loc = self.page.locator(sel)
            try:
                n = loc.count()
            except Exception:
                continue
            for i in range(min(n, 12) - 1, -1, -1):
                el = loc.nth(i)
                try:
                    if not el.is_visible(timeout=600):
                        continue
                except Exception:
                    continue
                try:
                    el.click(timeout=3000)
                    el.evaluate(
                        """el => { el.focus(); if ('value' in el) el.value=''; """
                        """else { el.innerHTML=''; el.innerText=''; } }"""
                    )
                    self.page.keyboard.insert_text(full)
                    return True
                except Exception:
                    continue
        try:
            self.page.evaluate(
                """t => { const els = document.querySelectorAll('[contenteditable="true"],[contenteditable]'); """
                """const el = els[els.length-1] || document.querySelector('textarea'); """
                """if (el) { el.focus(); if ('value' in el) el.value=t; else el.innerText=t; } }""",
                full,
            )
            return True
        except Exception:
            return False

    def _click_publish(self) -> bool:
        """
        点击真正提交笔记的按钮：先滚到底部，再等按钮可点（灰按钮点了无效）。
        优先「发布笔记」，避免点到侧栏/定时发布。
        """
        self.page.wait_for_timeout(2000)
        try:
            self.page.evaluate(
                '() => window.scrollTo(0, document.documentElement.scrollHeight)'
            )
        except Exception:
            pass
        self.page.wait_for_timeout(600)

        primary_labels = ('发布笔记', '发布', '立即发布')
        for label in primary_labels:
            try:
                btn = self.page.get_by_role(
                    'button', name=re.compile(rf'^\s*{re.escape(label)}\s*$')
                )
                if btn.count() == 0:
                    btn = self.page.locator('button').filter(
                        has_text=re.compile(rf'^\s*{re.escape(label)}\s*$')
                    )
                target = btn.last
                target.wait_for(state='visible', timeout=90000)
                expect(target).to_be_enabled(timeout=120000)
                target.scroll_into_view_if_needed()
                target.click(timeout=20000)
                self.page.wait_for_timeout(2500)

                # 二次弹窗 / 全屏确认
                for sub in ('发布笔记', '发布', '确定', '确认', '立即发布'):
                    try:
                        dlg = self.page.locator(
                            '[role="dialog"], [class*="modal"], [class*="Modal"], [class*="drawer"]'
                        )
                        if dlg.count():
                            inner = dlg.last.locator('button').filter(
                                has_text=re.compile(rf'^\s*{re.escape(sub)}\s*$')
                            )
                            if inner.count() and inner.first.is_visible(timeout=2000):
                                inner.first.click(timeout=10000)
                                self.page.wait_for_timeout(1200)
                                break
                    except Exception:
                        pass
                    try:
                        flo = self.page.locator('button').filter(
                            has_text=re.compile(rf'^\s*{re.escape(sub)}\s*$')
                        )
                        if flo.count() > 1 and flo.last.is_visible(timeout=800):
                            flo.last.click(timeout=8000)
                            self.page.wait_for_timeout(800)
                    except Exception:
                        pass
                return True
            except Exception as e:
                logger.debug('发布按钮尝试 %s: %s', label, e)
                continue
        return False

    def _verify_publish_outcome(
        self, start_url: str, timeout_ms: int = 120000
    ) -> Tuple[bool, str, Optional[str]]:
        """
        等待跳转、成功提示或明确失败文案；避免未提交仍返回 success。
        """
        deadline = time.time() + timeout_ms / 1000.0
        err_hint: Optional[str] = None
        while time.time() < deadline:
            u = self.page.url
            ul = (u or '').lower()
            if any(
                x in ul
                for x in ('/explore/', '/discovery/', 'note/', 'detail', '/success', 'notedetail')
            ):
                return True, u, None
            try:
                ok = self.page.get_by_text(re.compile(r'发布成功|已发布'))
                if ok.first.is_visible(timeout=400):
                    return True, u, None
            except Exception:
                pass
            try:
                bad = self.page.get_by_text(
                    re.compile(r'失败|错误|违规|未通过|请修改|不能为空|上传失败')
                )
                if bad.first.is_visible(timeout=300):
                    try:
                        err_hint = bad.first.inner_text()[:300]
                    except Exception:
                        err_hint = '页面提示失败'
                    return False, u, err_hint
            except Exception:
                pass
            time.sleep(0.55)

        u = self.page.url
        if (u or '').rstrip('/') == (start_url or '').rstrip('/'):
            return (
                False,
                u,
                '未检测到发布完成（可能仍停留在编辑页：请检查是否需选封面/话题，或按钮仍为灰色）',
            )
        return False, u, '等待发布结果超时，请在浏览器窗口内确认是否已成功'

    def publish(self, title: str, content: str, images: List[str]) -> PublishResult:
        """
        发布小红书图文笔记。
        title / content 由上层组装；此处将标题与正文合并为笔记正文。
        """
        tmp_files: List[str] = []
        try:
            print(f"📤 正在打开 {self.PLATFORM_NAME} 发布页面...")
            self.page.goto(
                self.PUBLISH_URL,
                wait_until='domcontentloaded',
                timeout=90000,
            )
            self.page.wait_for_timeout(2000)
            try:
                self.page.wait_for_load_state('networkidle', timeout=20000)
            except Exception:
                pass
            self.page.wait_for_timeout(1500)

            # 与 ensure_logged_in 同一套规则，避免 URL 查询串含 login 时误判、重复等登录而卡住
            if self.url_looks_like_need_login(self.page.url):
                print(f"📱 发布页需要登录，请完成扫码…")
                if not self.wait_for_login(timeout=180):
                    return PublishResult(
                        success=False, platform=self.PLATFORM_NAME, error='登录超时'
                    )
                # 本地 JSON 仍是旧会话；重新登录后立即落盘，否则 stop 后下次仍加载过期态
                if self.persist_session():
                    print(f"   ✅ 已保存刷新后的登录态（发布页会话失效后重登）")
                self.page.goto(self.PUBLISH_URL, wait_until='domcontentloaded', timeout=90000)
                self.page.wait_for_timeout(2000)

            self._dismiss_overlays()
            self._ensure_graphic_note_tab()
            self._dismiss_overlays()
            if not self._wait_publish_shell(45000):
                logger.warning('发布页关键元素未在超时内出现，仍尝试继续…')

            upload_paths, tmp_files = self._normalize_upload_paths(images)
            if not upload_paths:
                return PublishResult(
                    success=False, platform=self.PLATFORM_NAME, error='没有可用的图片文件'
                )

            print(f"📷 正在上传 {len(upload_paths)} 张图片…")
            # 页面异步渲染后可能回到默认 tab，上传前再切一次图文区
            self._ensure_graphic_note_tab()
            if not self._set_input_files_on_note_uploader(upload_paths):
                return PublishResult(
                    success=False,
                    platform=self.PLATFORM_NAME,
                    error='未找到可用的图片上传控件（页面结构可能已更新，或需先切换到图文发布）',
                )
            print(f"⏳ 等待图片处理完成（避免发布按钮不可点）…")
            self._wait_images_processed()

            text_body = (content or '').strip()

            print(f"✍️  正在填写正文...")
            if not self._fill_editor(title or '', text_body):
                return PublishResult(
                    success=False,
                    platform=self.PLATFORM_NAME,
                    error='未找到可编辑正文区域，页面结构可能已更新',
                )
            self.page.wait_for_timeout(1200)
            try:
                self.page.evaluate(
                    '() => window.scrollTo(0, document.documentElement.scrollHeight)'
                )
            except Exception:
                pass
            self.page.wait_for_timeout(800)

            before_submit_url = self.page.url
            print(f"🚀 正在发布…")
            if not self._click_publish():
                return PublishResult(
                    success=False,
                    platform=self.PLATFORM_NAME,
                    error='未找到可用的「发布」按钮或按钮一直处于禁用（请检查封面/话题/正文是否必填）',
                )

            try:
                self.page.wait_for_load_state('networkidle', timeout=25000)
            except Exception:
                pass

            print(f"⏳ 等待发布结果…")
            ok, final_url, verr = self._verify_publish_outcome(before_submit_url, 120000)
            if ok:
                print(f"✅ 发布成功！URL: {final_url}")
                return PublishResult(
                    success=True,
                    platform=self.PLATFORM_NAME,
                    url=final_url,
                    post_id=None,
                )
            return PublishResult(
                success=False,
                platform=self.PLATFORM_NAME,
                error=verr or '发布未确认成功',
                url=final_url,
            )

        except Exception as e:
            logger.error(f"发布失败: {e}")
            return PublishResult(success=False, platform=self.PLATFORM_NAME, error=str(e))
        finally:
            for t in tmp_files:
                try:
                    os.remove(t)
                except Exception:
                    pass


class DouyinPublisher(XiaohongshuPublisher):
    """
    抖音创作者中心图文发布。
    继承小红书发布器的通用上传/填文/点发布逻辑，重写入口 URL、登录判断与「发布图文」Tab。
    发布页: https://creator.douyin.com/creator-micro/content/upload
    """

    PLATFORM_NAME = "抖音"
    PUBLISH_URL = (
        "https://creator.douyin.com/creator-micro/content/upload"
        "?enter_from=dou_web"
    )

    def __init__(self, headless: bool = False):
        # 不调用 XiaohongshuPublisher.__init__，避免写入小红书 session 路径
        RPAPublisher.__init__(self, headless)
        self.session_file = os.path.join(
            os.path.dirname(__file__),
            'sessions',
            'douyin.json',
        )

    @staticmethod
    def _douyin_host_path(url: str) -> Tuple[str, str]:
        try:
            p = urlparse(url or '')
            return (p.hostname or '').lower(), (p.path or '').lower()
        except Exception:
            return '', ''

    @classmethod
    def url_looks_like_need_login(cls, url: str) -> bool:
        if not (url or '').strip():
            return True
        host, path = cls._douyin_host_path(url)
        if host and 'douyin.com' not in host:
            return False
        if 'passport' in host:
            return True
        if cls._path_suggests_login_gate(path):
            return True
        return False

    def _has_douyin_session_cookie(self) -> bool:
        try:
            if not self.context:
                return False
            for c in self.context.cookies():
                dom = (c.get('domain') or '').lower()
                name = (c.get('name') or '').lower()
                if 'douyin.com' not in dom:
                    continue
                if any(
                    x in name
                    for x in (
                        'sessionid',
                        'sid_tt',
                        'uid_tt',
                        'odin_tt',
                        'passport_csrf_token',
                        'ttwid',
                    )
                ):
                    return True
            return False
        except Exception:
            return False

    def ensure_logged_in(self) -> bool:
        try:
            url = self.page.url or ''
            if not url.strip() or url.strip().lower() == 'about:blank':
                return False
            if self.url_looks_like_need_login(url):
                return False
            host, path = self._douyin_host_path(url)
            if not host:
                return False
            if host == 'creator.douyin.com':
                return True
            if 'douyin.com' in host and 'passport' not in host:
                if self._path_suggests_login_gate(path):
                    return False
                if self._has_douyin_session_cookie():
                    return True
            return False
        except Exception:
            return False

    def wait_for_login(self, timeout: int = 180):
        print(f"⏳ 请在打开的浏览器中扫码登录 {self.PLATFORM_NAME}…")
        start = time.time()
        try:
            cur = (self.page.url or '').strip().lower()
            if not cur or cur == 'about:blank':
                self.page.goto('https://creator.douyin.com/', timeout=20000)
                self.page.wait_for_timeout(1500)
        except Exception as e:
            logger.warning('打开抖音创作者中心: %s', e)

        last_log = 0.0
        nudge_done = False
        while time.time() - start < timeout:
            if self.ensure_logged_in():
                print(f"✅ 登录成功！")
                return True
            try:
                if self._has_douyin_session_cookie() and not nudge_done:
                    host, _ = self._douyin_host_path(self.page.url or '')
                    if host and host != 'creator.douyin.com' and 'douyin.com' in host:
                        print(f"   ↪ 检测到会话，正在进入创作者中心…")
                        self.page.goto(
                            'https://creator.douyin.com/',
                            wait_until='domcontentloaded',
                            timeout=30000,
                        )
                        self.page.wait_for_timeout(1500)
                        nudge_done = True
                        if self.ensure_logged_in():
                            print(f"✅ 登录成功！")
                            return True
            except Exception as e:
                logger.debug('抖音会话跳转: %s', e)

            now = time.time()
            if now - last_log >= 12:
                last_log = now
                try:
                    u = self.page.url
                    ck = self._has_douyin_session_cookie()
                    print(f"   …仍在等待登录 当前URL: {u[:120]}…  sessionCookie≈{ck}")
                except Exception:
                    pass
            time.sleep(2)
        return False

    def _ensure_graphic_note_tab(self) -> None:
        """
        抖音图文：点击「发布图文」。
        结构示例: <div class="tab-item-BcCLTS">发布图文</div>（class 后缀可能随构建变化，用 *tab-item* 匹配）
        """
        self.page.wait_for_timeout(500)
        try:
            tab = self.page.locator('[class*="tab-item"]').filter(
                has_text=re.compile(r'^\s*发布图文\s*$')
            )
            if tab.count() == 0:
                tab = self.page.get_by_text('发布图文', exact=True)
            if tab.count() and tab.first.is_visible(timeout=5000):
                tab.first.click(timeout=12000)
                self.page.wait_for_timeout(2000)
                print('   ✅ 已切换到「发布图文」')
                return
        except Exception as e:
            logger.debug('发布图文 tab: %s', e)
        try:
            self.page.get_by_text('发布图文', exact=False).first.click(timeout=8000)
            self.page.wait_for_timeout(1800)
            print('   ✅ 已点击「发布图文」（文案回退）')
        except Exception as e:
            logger.warning('未找到「发布图文」入口: %s', e)

    def _click_publish(self) -> bool:
        """抖音按钮文案多为「发布」「发布作品」，兼容小红书父类逻辑。"""
        self.page.wait_for_timeout(2000)
        try:
            self.page.evaluate(
                '() => window.scrollTo(0, document.documentElement.scrollHeight)'
            )
        except Exception:
            pass
        self.page.wait_for_timeout(600)

        primary_labels = ('发布作品', '发布', '立即发布', '发布笔记')
        for label in primary_labels:
            try:
                btn = self.page.get_by_role(
                    'button', name=re.compile(rf'^\s*{re.escape(label)}\s*$')
                )
                if btn.count() == 0:
                    btn = self.page.locator('button').filter(
                        has_text=re.compile(rf'^\s*{re.escape(label)}\s*$')
                    )
                target = btn.last
                target.wait_for(state='visible', timeout=90000)
                expect(target).to_be_enabled(timeout=120000)
                target.scroll_into_view_if_needed()
                target.click(timeout=20000)
                self.page.wait_for_timeout(2500)
                for sub in ('发布作品', '发布', '确定', '确认', '立即发布'):
                    try:
                        dlg = self.page.locator(
                            '[role="dialog"], [class*="modal"], [class*="Modal"], [class*="drawer"]'
                        )
                        if dlg.count():
                            inner = dlg.last.locator('button').filter(
                                has_text=re.compile(rf'^\s*{re.escape(sub)}\s*$')
                            )
                            if inner.count() and inner.first.is_visible(timeout=2000):
                                inner.first.click(timeout=10000)
                                self.page.wait_for_timeout(1200)
                                break
                    except Exception:
                        pass
                    try:
                        flo = self.page.locator('button').filter(
                            has_text=re.compile(rf'^\s*{re.escape(sub)}\s*$')
                        )
                        if flo.count() > 1 and flo.last.is_visible(timeout=800):
                            flo.last.click(timeout=8000)
                            self.page.wait_for_timeout(800)
                    except Exception:
                        pass
                return True
            except Exception as e:
                logger.debug('抖音发布按钮尝试 %s: %s', label, e)
                continue
        return False

    def _verify_publish_outcome(
        self, start_url: str, timeout_ms: int = 120000
    ) -> Tuple[bool, str, Optional[str]]:
        deadline = time.time() + timeout_ms / 1000.0
        err_hint: Optional[str] = None
        while time.time() < deadline:
            u = self.page.url
            ul = (u or '').lower()
            if '/login' not in ul and (
                '/video/' in ul
                or 'modal_id=' in ul
                or 'aweme_id=' in ul
                or ('douyin.com/user/' in ul and 'upload' not in ul)
            ):
                return True, u, None
            if 'creator.douyin.com' in ul and '/upload' not in ul and 'content' in ul:
                return True, u, None
            try:
                ok = self.page.get_by_text(
                    re.compile(r'发布成功|已发布|上传成功')
                )
                if ok.first.is_visible(timeout=400):
                    return True, u, None
            except Exception:
                pass
            try:
                bad = self.page.get_by_text(
                    re.compile(r'失败|错误|违规|未通过|请修改|不能为空|上传失败')
                )
                if bad.first.is_visible(timeout=300):
                    try:
                        err_hint = bad.first.inner_text()[:300]
                    except Exception:
                        err_hint = '页面提示失败'
                    return False, u, err_hint
            except Exception:
                pass
            time.sleep(0.55)

        u = self.page.url
        if (u or '').rstrip('/') == (start_url or '').rstrip('/'):
            return (
                False,
                u,
                '未检测到发布完成（请检查是否需选封面/话题/音乐等必填项）',
            )
        return False, u, '等待发布结果超时，请在浏览器窗口内确认是否已成功'


class KuaishouPublisher(RPAPublisher):
    """快手 RPA 发布器"""

    PLATFORM_NAME = "快手"
    PUBLISH_URL = "https://cp.kuaishou.com/upload"

    def __init__(self, headless: bool = False):
        super().__init__(headless=headless)
        self.session_file = os.path.join(
            os.path.dirname(__file__),
            'sessions', 'kuaishou.json'
        )

    def ensure_logged_in(self) -> bool:
        try:
            url = (self.page.url or '').lower()
            if not url or url == 'about:blank':
                return False
            if 'login' in url or 'sign' in url:
                return False
            return 'cp.kuaishou.com' in url
        except Exception:
            return False

    def publish(self, title: str, content: str, images: List[str]) -> PublishResult:
        try:
            print(f"📤 正在打开 {self.PLATFORM_NAME} 发布页面...")
            self.page.goto(self.PUBLISH_URL, timeout=30000)
            self.page.wait_for_timeout(3000)
            return PublishResult(
                success=False,
                platform=self.PLATFORM_NAME,
                error="快手发布功能开发中，请先手动发布"
            )
        except Exception as e:
            return PublishResult(success=False, platform=self.PLATFORM_NAME, error=str(e))


def get_publisher(platform: str, headless: bool = False) -> RPAPublisher:
    """获取对应平台的发布器"""
    platforms = {
        'xiaohongshu': XiaohongshuPublisher,
        'douyin': DouyinPublisher,
        'kuaishou': KuaishouPublisher,
        '小红书': XiaohongshuPublisher,
        '抖音': DouyinPublisher,
        '快手': KuaishouPublisher,
    }
    cls = platforms.get(platform)
    if not cls:
        raise ValueError(f"不支持的平台: {platform}")
    return cls(headless=headless)
