"""HTTP + browser fetching.

- Plain HTTP (requests) for JSON/HTML that the site serves publicly.
- Playwright (Chromium, persistent profile on this PC) for pages that need JavaScript,
  a logged-in session (your own account), or a human check.
- When a bot check / captcha page appears, the browser is opened VISIBLY, the PC beeps,
  and the worker waits for YOU to complete the check. Nothing is solved automatically.
"""
from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass

import requests

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0 Safari/537.36')

CHALLENGE_TITLE = re.compile(r'just a moment|attention required|access denied|verify you are human|'
                             r'are you a robot|security check|captcha|pardon our interruption|'
                             r'please verify|checking your browser|请稍候|安全验证|人机验证', re.I)
CHALLENGE_BODY = re.compile(r'cf-challenge|challenge-platform|g-recaptcha|h-captcha|hcaptcha|turnstile|'
                            r'px-captcha|_Incapsula_|datadome|perimeterx|captcha-delivery', re.I)
LOGIN_HINT = re.compile(r'/(login|signin|sign-in|account/login|member/login|user/login)\b', re.I)


class BlockedError(Exception):
    """Bot check not completed in time."""


class LoginRequiredError(Exception):
    """Site requires login and no valid session in the browser profile."""


class StopRequested(Exception):
    pass


@dataclass
class Page:
    url: str
    status: int
    text: str
    final_url: str = ''
    via: str = 'http'


def looks_like_challenge(status: int, html: str, title: str = '') -> bool:
    head = (html or '')[:60000]
    if title and CHALLENGE_TITLE.search(title):
        return True
    m = re.search(r'<title[^>]*>(.*?)</title>', head, re.I | re.S)
    if m and CHALLENGE_TITLE.search(m.group(1)):
        return True
    if status in (403, 429, 503) and CHALLENGE_BODY.search(head):
        return True
    if CHALLENGE_BODY.search(head) and len(re.sub(r'<[^>]+>', '', head)) < 3000:
        return True
    return False


META_CHARSET = re.compile(rb'<meta[^>]+charset=["\']?([\w-]+)', re.I)


def fix_encoding(r):
    """Chinese sites (gb2312/gbk) often send no charset header -> requests guesses ISO-8859-1."""
    m = META_CHARSET.search(r.content[:4000] or b'')
    declared = (m.group(1).decode('ascii', 'ignore').lower() if m else '')
    if declared in ('gb2312', 'gbk', 'gb18030'):
        r.encoding = 'gb18030'          # superset, never fails on gb2312 pages
    elif declared and (not r.encoding or r.encoding.lower() == 'iso-8859-1'):
        r.encoding = declared


def beep():
    try:
        if sys.platform.startswith('win'):
            import winsound
            for _ in range(3):
                winsound.Beep(1200, 250)
        else:
            print('\a', end='', flush=True)
    except Exception:
        pass


class Fetcher:
    def __init__(self, profile_dir: str, delay: float = 1.0, verify_timeout: int = 300, log=print,
                 headed: bool = False):
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'})
        self.profile_dir = os.path.abspath(profile_dir)
        self.delay = delay
        self.verify_timeout = verify_timeout
        self.log = log
        self.force_headed = headed
        self.page_timeout = 60   # seconds; slow sites can raise it via sites.json timeout_s
        self.http_timeout = 30
        self._pw = None
        self._ctx = None
        self._page = None
        self._tabs = {}
        self._headed = False
        self._last = 0.0

    # ----------------------------------------------------------- throttle
    def wait(self, delay=None):
        d = self.delay if delay is None else delay
        gap = time.time() - self._last
        if gap < d:
            time.sleep(d - gap)
        self._last = time.time()

    # ----------------------------------------------------------- plain HTTP
    def http_get(self, url: str, accept='text/html', delay=None, retries=2) -> Page:
        last = None
        for attempt in range(retries + 1):
            self.wait(delay)
            try:
                r = self.session.get(url, headers={'Accept': accept}, timeout=self.http_timeout, allow_redirects=True)
                if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(2 * (attempt + 1) ** 2)
                    continue
                fix_encoding(r)
                return Page(url, r.status_code, r.text, r.url, 'http')
            except requests.RequestException as e:
                last = e
                if attempt < retries:
                    self.log(f'  Lỗi mạng ({type(e).__name__}), thử lại {attempt + 1}/{retries}: {url}')
                time.sleep(min(30, 3 * (attempt + 1)))
        raise RuntimeError(f'HTTP lỗi khi tải {url}: {last}')

    # ----------------------------------------------------------- browser
    def _launch(self, headed: bool):
        from playwright.sync_api import sync_playwright
        if self._ctx and self._headed == headed:
            return
        self.close_browser()
        if not self._pw:
            self._pw = sync_playwright().start()
        os.makedirs(self.profile_dir, exist_ok=True)
        self._ctx = self._pw.chromium.launch_persistent_context(
            self.profile_dir, headless=not headed, viewport={'width': 1366, 'height': 900},
            locale='en-US')
        self._ctx.set_default_timeout(self.page_timeout * 1000)
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._tabs = {'main': self._page}
        self._headed = headed

    @property
    def page(self):
        if not self._ctx:
            self._launch(self.force_headed)
        return self._page

    def close_browser(self):
        try:
            if self._ctx:
                self._ctx.close()
        except Exception:
            pass
        self._ctx = self._page = None
        self._tabs = {}

    def tab(self, name='main'):
        if not self._ctx:
            self._launch(self.force_headed)
        try:
            if name not in self._tabs or self._tabs[name].is_closed():
                self._tabs[name] = self._ctx.new_page()
        except Exception:   # Chrome window was closed by hand -> start it again instead of failing every page
            headed = bool(self._headed)
            self.close_browser()
            self._launch(headed)
            if name not in self._tabs:
                self._tabs[name] = self._ctx.new_page()
        return self._tabs[name]

    def close(self):
        self.close_browser()
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._pw = None

    def browser_get(self, url: str, wait_selector: str = '', login_required=False, delay=None,
                    tab='main', login_wait=True) -> Page:
        """Open url in the browser; if a bot check appears, show the window and wait for the user.
        login_wait=False: a login page raises LoginRequiredError at once (the caller uses normal Chrome)."""
        self.wait(delay)
        page = self.tab(tab)
        page.set_default_timeout(self.page_timeout * 1000)
        resp = page.goto(url, wait_until='domcontentloaded', timeout=self.page_timeout * 1000)
        status = resp.status if resp else 0
        self._settle(wait_selector, page)
        html, title = page.content(), page.title()
        if looks_like_challenge(status, html, title):
            html, status = self.wait_for_human(url, wait_selector, tab)
            page = self.tab(tab)
        if self._is_login_page(page.url, html):
            if not login_wait:
                raise LoginRequiredError('Trang yêu cầu đăng nhập')
            self.wait_for_user(url, lambda h, u: not self._has_login_form(h),
                               'TRANG YÊU CẦU ĐĂNG NHẬP', 'Hãy đăng nhập trong cửa sổ Chrome vừa mở.', tab,
                               error=LoginRequiredError)
            page = self.tab(tab)
            if page.url.split('#')[0] != url.split('#')[0]:   # web chuyển về trang chủ sau khi đăng nhập
                page.goto(url, wait_until='domcontentloaded')
                self._settle(wait_selector, page)
            html, status = page.content(), 200
        return Page(url, status, html, page.url, 'browser')

    def _settle(self, wait_selector: str, page=None):
        page = page or self._page
        try:
            if wait_selector:
                page.wait_for_selector(wait_selector, timeout=15000)
            else:
                page.wait_for_load_state('networkidle', timeout=12000)
        except Exception:
            pass

    @staticmethod
    def _has_login_form(html: str) -> bool:
        has_pw = re.search(r'<input[^>]+type=["\']?password', html or '', re.I)
        few_links = len(re.findall(r'<a\s', html or '', re.I)) < 25
        return bool(has_pw and few_links)

    @staticmethod
    def _is_login_page(url: str, html: str) -> bool:
        return bool(LOGIN_HINT.search(url or '')) or Fetcher._has_login_form(html)

    def wait_for_human(self, url: str, wait_selector: str = '', tab='main'):
        """Bot check / captcha: show the window and wait until it is gone."""
        html = self.wait_for_user(url, lambda h, u: not looks_like_challenge(200, h),
                                  'GẶP KIỂM TRA BOT', 'Hãy xác thực trong cửa sổ Chrome vừa mở.', tab,
                                  wait_selector=wait_selector)
        return html, 200

    def wait_for_user(self, url, done, reason, todo, tab='main', wait_selector='', timeout=None,
                      error=BlockedError):
        """Open the page VISIBLY, beep, and poll until done(html, current_url) is True.
        Nothing is clicked or solved automatically: the person does it in the window."""
        timeout = timeout or self.verify_timeout
        if not self._headed:
            self._launch(True)
            try:
                self.tab(tab).goto(url, wait_until='domcontentloaded', timeout=self.page_timeout * 1000)
            except Exception:
                pass
        page = self.tab(tab)
        try:
            page.bring_to_front()
        except Exception:
            pass
        beep()
        self.log(f'>>> {reason}: {url}\n>>> {todo} Worker chờ tối đa {timeout} giây...')
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(3)
            try:
                html, cur = page.content(), page.url
            except Exception:
                continue
            if done(html, cur):
                self._settle(wait_selector, page)
                self.log('>>> OK, tiếp tục quét (cửa sổ giữ mở đến hết link này).')
                return page.content()
        raise error(f'{reason}: không xử lý xong trong {timeout}s; đã lưu phần quét được.')

    def browser_fetch_json(self, url: str):
        """GET a JSON URL inside the browser (same cookies as the visible page)."""
        page = self.tab('main')
        self.wait()
        res = page.evaluate("""async (u) => {
            const r = await fetch(u, {headers: {'Accept': 'application/json'}, credentials: 'include'});
            return {status: r.status, text: await r.text()};
        }""", url)
        return Page(url, res['status'], res['text'], url, 'browser')
