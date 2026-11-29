#!/usr/bin/env python3
"""
WorldQuant BRAIN Forum Functions - Python Version
Comprehensive forum functionality including glossary, search, and post viewing using Playwright.
"""

import asyncio
import base64
import re
import sys
import time
from datetime import datetime
from typing import Dict, Any, List, Optional
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse

def log(message: str, level: str = "INFO"):
    """Log message with timestamp."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] [{level}] {message}", file=sys.stderr)

try:
    from playwright.async_api import async_playwright
except ImportError:
    log("Playwright not installed. Please install it with: pip install playwright", "ERROR")
    async_playwright = None

from bs4 import BeautifulSoup
import requests
import os


_BROWSER_PATH_CACHE = None
_BROWSER_PATH_CHECKED = False


def _html_to_text(html: str) -> str:
    """Convert forum HTML fragments to readable plain text."""
    if not html:
        return ""
    soup = BeautifulSoup(html, 'html.parser')
    text = soup.get_text(separator='\n')
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return '\n'.join(lines)


def _extract_post_id(post_url_or_id: str) -> str:
    """Extract numeric forum post id from a raw id, slug, or full URL."""
    if not post_url_or_id:
        raise ValueError("Forum post id is required")
    match = re.search(r'/posts/(\d+)|^(\d+)', str(post_url_or_id))
    post_id = next((group for group in match.groups() if group), None) if match else None
    if not post_id:
        raise ValueError(f"Could not extract forum post id from: {post_url_or_id}")
    return post_id


def _extract_locale(post_url_or_id: str, default: str = "zh-cn") -> str:
    """Extract forum locale from URL when present."""
    if isinstance(post_url_or_id, str):
        match = re.search(r'/hc/([^/]+)/community/posts/', post_url_or_id)
        if match:
            return match.group(1)
    return default


def _normalize_locale(locale: str) -> str:
    """Validate and normalize a supported forum locale."""
    normalized = str(locale or "zh-cn").strip().lower().replace("_", "-")
    if normalized not in {"en-us", "zh-cn"}:
        raise ValueError("Forum locale must be 'en-us' or 'zh-cn'.")
    return normalized


def _extract_help_center_locale(url: str) -> Optional[str]:
    """Extract the locale actually resolved by the Zendesk help center."""
    match = re.search(r"/hc/([^/?#]+)", str(url or ""), flags=re.IGNORECASE)
    return match.group(1).lower() if match else None


def _search_result_post_url(href: str, base_url: str, locale: str) -> str:
    """Resolve Zendesk's tracked search-click link to its community post URL."""
    if not href:
        return ""
    absolute_url = urljoin(base_url, href)
    parsed = urlparse(absolute_url)
    direct_match = re.search(r"/community/posts/(\d+)", parsed.path)
    if direct_match:
        return absolute_url

    encoded_data = parse_qs(parsed.query).get("data", [""])[0]
    encoded_payload = unquote(encoded_data.split("--", 1)[0])
    try:
        decoded_payload = base64.b64decode(
            encoded_payload + "=" * (-len(encoded_payload) % 4)
        )
    except (ValueError, TypeError):
        return absolute_url

    post_match = re.search(rb"/community/posts/(\d+)", decoded_payload)
    if not post_match:
        return absolute_url
    return f"{base_url.rstrip('/')}/hc/{locale}/community/posts/{post_match.group(1).decode()}"


def _parse_forum_search_page(content: str, base_url: str, locale: str) -> List[Dict[str, Any]]:
    """Parse current and legacy Zendesk community search result markup."""
    soup = BeautifulSoup(content, "html.parser")
    result_items = soup.select(
        "li.wq-sr-item--community_post, li.search-result-list-item"
    )
    parsed_results: List[Dict[str, Any]] = []

    for item in result_items:
        title_element = item.select_one(
            "h2.search-result-title a, h3.search-result-title a, .wq-sr-title a"
        )
        if not title_element:
            continue

        title = title_element.get_text(" ", strip=True)
        link = _search_result_post_url(title_element.get("href", ""), base_url, locale)
        snippet_element = item.select_one(
            ".search-results-description, .search-result-description, .wq-sr-snippet"
        )

        votes = 0
        comments = 0
        for stat in item.select(".wq-sr-stat"):
            label = stat.get("title", "").lower()
            match = re.search(r"\d+", stat.get("title", "") or stat.get_text(" ", strip=True))
            if not match:
                continue
            if "vote" in label:
                votes = int(match.group())
            elif "comment" in label:
                comments = int(match.group())

        if not votes:
            vote_text = item.select_one(
                ".search-result-votes span[aria-hidden='true']"
            )
            vote_match = re.search(r"\d+", vote_text.get_text(strip=True)) if vote_text else None
            votes = int(vote_match.group()) if vote_match else 0
        if not comments:
            comment_text = item.select_one(
                ".search-result-meta-count span[aria-hidden='true']"
            )
            comment_match = re.search(r"\d+", comment_text.get_text(strip=True)) if comment_text else None
            comments = int(comment_match.group()) if comment_match else 0

        author_element = item.select_one(".wq-sr-author")
        meta_group = item.select_one("ul.meta-group")
        if author_element:
            author = author_element.get_text(strip=True)
        elif meta_group:
            meta_data = meta_group.select("li.meta-data")
            author = meta_data[0].get_text(strip=True) if meta_data else "Unknown"
        else:
            author = "Unknown"

        time_element = item.select_one(".wq-sr-date time, ul.meta-group time, time")
        post_date = (
            time_element.get("datetime", time_element.get_text(strip=True))
            if time_element
            else "Unknown"
        )
        breadcrumbs = [
            node.get_text(strip=True)
            for node in item.select(".wq-sr-path .wq-sr-step, ol.search-result-breadcrumbs li")
        ]

        parsed_results.append(
            {
                "title": title,
                "link": link,
                "snippet": snippet_element.get_text(" ", strip=True) if snippet_element else "",
                "votes": votes,
                "comments": comments,
                "author": author,
                "date": post_date,
                "breadcrumbs": breadcrumbs,
            }
        )
    return parsed_results

# 导入浏览器设置模块
def get_browser_path():
    """获取可用的浏览器路径"""
    global _BROWSER_PATH_CACHE, _BROWSER_PATH_CHECKED
    if _BROWSER_PATH_CHECKED:
        return _BROWSER_PATH_CACHE
    try:
        # 尝试直接导入
        import browser_setup
        _BROWSER_PATH_CACHE = browser_setup.ensure_browser_available()
        _BROWSER_PATH_CHECKED = True
        return _BROWSER_PATH_CACHE
    except ImportError:
        # 如果直接导入失败，尝试从当前目录导入
        try:
            from pathlib import Path
            current_dir = Path(__file__).parent
            browser_setup_path = current_dir / "browser_setup.py"
            if browser_setup_path.exists():
                import sys
                sys.path.insert(0, str(current_dir))
                import browser_setup
                _BROWSER_PATH_CACHE = browser_setup.ensure_browser_available()
                _BROWSER_PATH_CHECKED = True
                return _BROWSER_PATH_CACHE
        except Exception:
            # Fallback: simple .env parser
            try:
                from pathlib import Path as _Path
                candidate = _Path(__file__).parent / ".env"
                if candidate.exists():
                    for _line in candidate.read_text().splitlines():
                        _line = _line.strip()
                        if not _line or _line.startswith('#') or '=' not in _line:
                            continue
                        _k, _v = _line.split('=', 1)
                        _k = _k.strip()
                        _v = _v.strip().strip('"').strip("'")
                        os.environ.setdefault(_k, _v)
            except Exception:
                pass
        
        # 如果都失败了，返回None使用默认设置
        log("未找到browser_setup模块，将使用默认Playwright浏览器", "WARNING")
        _BROWSER_PATH_CHECKED = True
        _BROWSER_PATH_CACHE = None
        return None

# --- Parsing Helper Functions (from playwright_forum_test.py) ---

def _is_navigation_or_metadata(line: str) -> bool:
    """Check if a line is navigation or metadata."""
    navigation_patterns = [
        r'^\d+ days? ago$',
        r'~\d+ minute read',
        r'^Follow',
        r'^Not yet followed',
        r'^Updated$',
        r'^AS\d+$',
        r'^[A-Z] - [A-Z] - [A-Z]',  # Letter navigation
        r'^A$',
        r'^B$',
        r'^[A-Z]$'  # Single letters
    ]
    return any(re.match(pattern, line.strip()) for pattern in navigation_patterns)

def _looks_like_term(line: str) -> bool:
    """Check if a line looks like a glossary term."""
    if len(line) > 100:
        return False
    if _is_navigation_or_metadata(line):
        return False
    definition_starters = ['the', 'a', 'an', 'this', 'that', 'it', 'is', 'are', 'was', 'were', 'for', 'to', 'in', 'on', 'at', 'by', 'with']
    first_word = line.lower().split(' ')[0] if line else ''
    if first_word and first_word in definition_starters:
        return False
    is_short = len(line) <= 80
    starts_with_capital = bool(re.match(r'^[A-Z]', line))
    has_all_caps = bool(re.match(r'^[A-Z\s\-\/\(\)]+$', line))
    has_reasonable_length = len(line) >= 2
    return is_short and has_reasonable_length and (starts_with_capital or has_all_caps)

def _parse_glossary_terms(content: str) -> List[Dict[str, str]]:
    """Parse glossary terms from HTML content."""
    soup = BeautifulSoup(content, 'html.parser')
    # Get text from the article body, which is more reliable than splitting the whole HTML
    article_body = soup.select_one('.article-body')
    if not article_body:
        return []
    
    # Use .get_text with a separator to preserve line breaks, which is key for the logic below
    lines = article_body.get_text(separator='\n').split('\n')
    
    terms = []
    current_term = None
    current_definition = []
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
            
        if _looks_like_term(line):
            if current_term:
                # Save the previous term
                terms.append({
                    "term": current_term,
                    "definition": " ".join(current_definition).strip()
                })
            # Start a new term
            current_term = line
            current_definition = []
        elif current_term:
            # Add to the current definition
            current_definition.append(line)
            
    # Add the last term
    if current_term:
        terms.append({
            "term": current_term,
            "definition": " ".join(current_definition).strip()
        })
        
    # Filter out invalid terms and improve quality
    return [term for term in terms if 
            len(term["term"]) > 0 and 
            len(term["definition"]) > 10 and
            not _is_navigation_or_metadata(term["term"]) and
            "ago" not in term["definition"] and
            "minute read" not in term["definition"]]

class ForumClient:
    """Forum client for WorldQuant BRAIN support site, using Playwright."""
    
    def __init__(self):
        # Load .env to allow overrides via environment
        try:
            from dotenv import load_dotenv, find_dotenv
            env_path = find_dotenv(usecwd=True)
            if env_path:
                load_dotenv(env_path, override=False)
            else:
                from pathlib import Path as _Path
                candidate = _Path(__file__).parent / ".env"
                if candidate.exists():
                    load_dotenv(candidate, override=False)
        except Exception:
            pass

        self.base_url = os.getenv("FORUM_SETTINGS_BASE_URL", "https://support.worldquantbrain.com")
        # timeouts: seconds in env -> milliseconds for playwright waits
        try:
            self.selector_timeout_ms = int(float(os.getenv("FORUM_SETTINGS_TIMEOUT", "15")) * 1000)
        except Exception:
            self.selector_timeout_ms = 15000
        # headless setting
        self.headless = str(os.getenv("FORUM_SETTINGS_HEADLESS", "true")).lower() in ("1","true","yes","on")
        try:
            self.max_concurrency = max(1, int(os.getenv("FORUM_MAX_CONCURRENCY", "1")))
        except Exception:
            self.max_concurrency = 1
        self._forum_operation_semaphore = asyncio.Semaphore(self.max_concurrency)
        # The session is mainly used for the initial authentication via brain_client
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36'
        })

    def _get_post_api_url(self, post_id: str) -> str:
        return f"{self.base_url}/api/v2/community/posts/{post_id}.json?include=users"

    def _get_comments_api_url(self, post_id: str, page: int) -> str:
        return f"{self.base_url}/api/v2/community/posts/{post_id}/comments.json?page={page}&include=users"

    async def _ensure_support_session(self, email: str, password: str, locale: str = "zh-cn", timeout_seconds: int = 30):
        """Establish a Zendesk support session using the authenticated BRAIN session."""
        try:
            from main import brain_client
        except ImportError:
            import sys
            from pathlib import Path
            current_dir = Path(__file__).parent
            sys.path.insert(0, str(current_dir))
            from main import brain_client

        try:
            await asyncio.wait_for(brain_client.ensure_authenticated(), timeout=timeout_seconds)
        except asyncio.TimeoutError:
            log(f"Authentication check timed out after {timeout_seconds}s, proceeding anyway.", "WARNING")
        except Exception:
            log("Authenticating with BRAIN platform...", "INFO")
            auth_result = await asyncio.wait_for(
                brain_client.authenticate(email, password),
                timeout=timeout_seconds
            )
            if auth_result.get('status') != 'authenticated':
                raise Exception("BRAIN platform authentication failed.")

        access_url = (
            "https://worldquantbrain.zendesk.com/access"
            f"?brand_id=1500000894061&locale={locale}"
            f"&return_to={self.base_url}/hc/{locale}"
        )

        def establish_session():
            return brain_client.session.get(
                access_url,
                timeout=timeout_seconds,
                allow_redirects=True,
                headers={
                    'User-Agent': self.session.headers['User-Agent'],
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                },
            )

        response = await asyncio.to_thread(establish_session)
        log(
            f"Support SSO handshake completed with status={response.status_code}, final_url={response.url}",
            "INFO"
        )
        return brain_client.session

    async def _get_support_json(self, session: requests.Session, url: str, timeout_seconds: int = 30) -> Dict[str, Any]:
        """Fetch forum JSON using the Zendesk-authenticated session."""
        def do_request():
            response = session.get(
                url,
                timeout=timeout_seconds,
                headers={
                    'User-Agent': self.session.headers['User-Agent'],
                    'Accept': 'application/json',
                },
            )
            response.raise_for_status()
            return response.json()

        return await asyncio.to_thread(do_request)

    async def _get_browser_context(
        self,
        p: Any,
        email: str,
        password: str,
        timeout_seconds: int = 30,
        locale: str = "zh-cn",
    ):
        """Authenticate and return a browser context with the BRAIN and Zendesk SSO session."""
        locale = _normalize_locale(locale)
        # Import brain_client here to avoid circular dependency
        try:
            from main import brain_client
        except ImportError:
            # 尝试从当前目录导入
            import sys
            from pathlib import Path
            current_dir = Path(__file__).parent
            sys.path.insert(0, str(current_dir))
            from main import brain_client
        
        # Avoid re-authenticating on every forum call: authenticate clears cookies and can
        # disrupt other concurrent tools using the same session.
        try:
            await asyncio.wait_for(brain_client.ensure_authenticated(), timeout=timeout_seconds)
        except asyncio.TimeoutError:
            log(f"Authentication check timed out after {timeout_seconds}s, proceeding anyway.", "WARNING")
        except Exception:
            log("Authenticating with BRAIN platform...", "INFO")
            try:
                auth_result = await asyncio.wait_for(
                    brain_client.authenticate(email, password),
                    timeout=timeout_seconds
                )
                if auth_result.get('status') != 'authenticated':
                    raise Exception("BRAIN platform authentication failed.")
                log("Successfully authenticated with BRAIN platform.", "SUCCESS")
            except asyncio.TimeoutError:
                log(f"Authentication timed out after {timeout_seconds}s, continuing with partial session.", "WARNING")

        # The forum is served by Zendesk. A BRAIN session alone is not sufficient:
        # establish the BRAIN -> Zendesk SSO redirect before copying cookies into
        # Playwright so the help center starts in an authenticated state.
        try:
            await asyncio.wait_for(
                self._ensure_support_session(
                    email,
                    password,
                    locale=locale,
                    timeout_seconds=timeout_seconds,
                ),
                timeout=timeout_seconds,
            )
        except Exception as e:
            # The subsequent page navigation is authoritative. Keep this fallback
            # for transient SSO failures, but do not silently treat a sign-in page
            # as an empty forum search result.
            log(f"Zendesk SSO preparation failed; continuing to verify in browser: {str(e)}", "WARNING")

        # 获取可用的浏览器路径
        browser_path = get_browser_path()
        
        # 设置浏览器启动参数 - 增强稳定性
        browser_args = [
            '--headless=new',
            '--no-sandbox',
            '--disable-dev-shm-usage',
            '--disable-gpu',
            '--disable-extensions',
            '--disable-background-networking',
            '--disable-sync',
            '--no-first-run'
        ]
        
        try:
            if browser_path and os.path.exists(browser_path):
                log(f"使用自定义浏览器路径: {browser_path}", "INFO")
                browser = await asyncio.wait_for(
                    p.chromium.launch(executable_path=browser_path, args=browser_args, timeout=timeout_seconds * 1000),
                    timeout=timeout_seconds + 10
                )
            else:
                log("使用默认Playwright浏览器", "INFO")
                browser = await asyncio.wait_for(
                    p.chromium.launch(headless=self.headless, args=browser_args, timeout=timeout_seconds * 1000),
                    timeout=timeout_seconds + 10
                )
        except asyncio.TimeoutError:
            raise Exception(f"Browser launch timed out after {timeout_seconds + 10}s")
            
        try:
            context = await asyncio.wait_for(
                browser.new_context(user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36'),
                timeout=timeout_seconds
            )
        except asyncio.TimeoutError:
            await browser.close()
            raise Exception("Browser context creation timed out")

        log("Transferring authentication session to browser...", "INFO")
        try:
            cookies = brain_client.session.cookies
            playwright_cookies = []
            for cookie in cookies:
                cookie_dict = {
                    'name': cookie.name,
                    'value': cookie.value,
                    'domain': cookie.domain if cookie.domain else '.worldquantbrain.com',
                    'path': cookie.path if cookie.path else '/',
                    'secure': cookie.secure if hasattr(cookie, 'secure') else True,
                    'httpOnly': 'HttpOnly' in cookie._rest if hasattr(cookie, '_rest') else False,
                    'sameSite': 'Lax'
                }
                if hasattr(cookie, 'expires') and cookie.expires:
                    cookie_dict['expires'] = cookie.expires
                playwright_cookies.append(cookie_dict)
            
            await asyncio.wait_for(context.add_cookies(playwright_cookies), timeout=10)
            log("Session transferred.", "SUCCESS")
        except Exception as e:
            log(f"Cookie transfer warning (continuing): {str(e)}", "WARNING")
        
        return browser, context

    async def get_glossary_terms(self, email: str, password: str) -> List[Dict[str, str]]:
        """Extract glossary terms from the forum using Playwright."""
        if async_playwright is None:
            raise ImportError("Playwright not available. Please install it with: pip install playwright")

        async with self._forum_operation_semaphore:
            async with async_playwright() as p:
                browser = None
                try:
                    log("Starting glossary extraction process with Playwright", "INFO")
                    browser, context = await self._get_browser_context(p, email, password)
                    
                    page = await context.new_page()
                    log("Navigating to BRAIN support forum glossary...", "INFO")
                    await page.goto("https://support.worldquantbrain.com/hc/en-us/articles/4902349883927-Click-here-for-a-list-of-terms-and-their-definitions")
                    
                    log("Extracting glossary content...", "INFO")
                    content = await page.content()
                    
                    terms = _parse_glossary_terms(content)
                    
                    log(f"Extracted {len(terms)} glossary terms", "SUCCESS")
                    return terms

                except Exception as e:
                    log(f"Glossary extraction failed: {str(e)}", "ERROR")
                    # Re-raise to be handled by the MCP server wrapper
                    raise
                finally:
                    if browser:
                        await browser.close()
                        log("Browser closed.", "INFO")

    async def search_forum_posts(self, email: str, password: str, search_query: str, max_results: int = 50, locale: str = "zh-cn") -> Dict[str, Any]:
        """Search for posts on the forum using Playwright, with pagination and timeout protection."""
        if async_playwright is None:
            raise ImportError("Playwright not available. Please install it with: pip install playwright")

        locale = _normalize_locale(locale)
        
        browser_context_timeout = 60
        navigation_timeout = 90
        result_list_timeout = 30
        overall_timeout = 180
        browser = None
        
        async def _do_search():
            nonlocal browser
            async with self._forum_operation_semaphore:
                async with async_playwright() as p:
                    try:
                        log(f"Starting forum search for '{search_query}'", "INFO")
                        browser, context = await asyncio.wait_for(
                            self._get_browser_context(
                                p,
                                email,
                                password,
                                browser_context_timeout,
                                locale=locale,
                            ),
                            timeout=browser_context_timeout
                        )

                        page = await asyncio.wait_for(context.new_page(), timeout=browser_context_timeout)
                        page.set_default_timeout(result_list_timeout * 1000)
                        page.set_default_navigation_timeout(navigation_timeout * 1000)
                        if hasattr(page, "route"):
                            try:
                                await page.route("**/*.{png,jpg,jpeg,gif,svg,woff,woff2,mp4}", lambda r: r.abort())
                            except Exception:
                                pass

                        search_results = []
                        page_num = 1
                        max_pages = 5  # Limit pages to prevent infinite loops
                        use_json_api_warmup = hasattr(context, "request")

                        while len(search_results) < max_results and page_num <= max_pages:
                            if page_num == 1 and use_json_api_warmup:
                                search_url = f"{self.base_url}/hc/{locale}"
                            else:
                                search_url = (
                                    f"{self.base_url}/hc/{locale}/search?page={page_num}"
                                    f"&query={quote_plus(search_query)}#results"
                                )
                            log(f"Navigating to search page {page_num}: {search_url}", "INFO")

                            try:
                                response = await asyncio.wait_for(
                                    page.goto(search_url, wait_until="domcontentloaded"),
                                    timeout=navigation_timeout
                                )
                                if page_num == 1 and use_json_api_warmup:
                                    for _ in range(10):
                                        cur = (page.url or "").lower()
                                        if "support.worldquantbrain.com/hc/" in cur and "restricted" not in cur and "sign-in" not in cur:
                                            break
                                        await asyncio.sleep(1)

                                if response and response.status == 404:
                                    log(f"Page {page_num} not found. End of results.", "INFO")
                                    break
                                if response and response.status == 403 and "restricted" not in (page.url or "").lower():
                                    message = "Forum access forbidden (HTTP 403) after Zendesk SSO."
                                    log(message, "WARNING")
                                    return {
                                        "success": False,
                                        "results": [],
                                        "total_found": 0,
                                        "requested_locale": locale,
                                        "resolved_locale": _extract_help_center_locale(page.url),
                                        "error": message,
                                    }

                                current_url = page.url.lower()
                                resolved_locale = _extract_help_center_locale(current_url)
                                if resolved_locale and resolved_locale != locale:
                                    message = (
                                        "Forum locale mismatch: "
                                        f"requested {locale}, resolved {resolved_locale}."
                                    )
                                    log(f"{message} url={page.url}", "WARNING")
                                    return {
                                        "success": False,
                                        "results": [],
                                        "total_found": 0,
                                        "requested_locale": locale,
                                        "resolved_locale": resolved_locale,
                                        "error": message,
                                    }
                                if "sign-in" in current_url or "/signin" in current_url or "/login" in current_url or "/restricted" in current_url:
                                    message = "Forum authentication required: search was redirected to a sign-in page."
                                    log(f"{message} url={page.url}", "WARNING")
                                    return {
                                        "success": False,
                                        "results": [],
                                        "total_found": 0,
                                        "requested_locale": locale,
                                        "resolved_locale": resolved_locale,
                                        "error": message,
                                    }

                                if page_num == 1 and use_json_api_warmup:
                                    per_page = min(max_results, 100)
                                    api_urls = [
                                        f"{self.base_url}/api/v2/help_center/community_posts/search.json?query={quote_plus(search_query)}&locale={locale}&per_page={per_page}",
                                        f"{self.base_url}/api/v2/help_center/articles/search.json?query={quote_plus(search_query)}&locale={locale}&per_page={per_page}",
                                    ]
                                    api_ok = False
                                    for api_url in api_urls:
                                        if len(search_results) >= max_results:
                                            break
                                        try:
                                            api_res = await context.request.get(api_url)
                                            if api_res.status == 200:
                                                api_ok = True
                                                payload = await api_res.json()
                                                for item in payload.get("results") or []:
                                                    title = item.get("title") or item.get("name") or ""
                                                    link = item.get("html_url") or ""
                                                    raw_body = item.get("details") or item.get("body") or item.get("snippet") or ""
                                                    snippet = _html_to_text(raw_body)[:400]
                                                    search_results.append({
                                                        "id": item.get("id"),
                                                        "title": title,
                                                        "link": link,
                                                        "snippet": snippet,
                                                        "votes": item.get("vote_sum", 0),
                                                        "comments": item.get("comment_count", 0),
                                                        "author": str(item.get("author_id", "Unknown")),
                                                        "date": item.get("created_at", "Unknown"),
                                                        "breadcrumbs": [],
                                                    })
                                                    if len(search_results) >= max_results:
                                                        break
                                        except Exception as api_err:
                                            log(f"Zendesk JSON API fallback triggered ({api_err})", "DEBUG")
                                    if api_ok and search_results:
                                        log(f"Found {len(search_results)} results via Zendesk JSON API for '{search_query}'", "SUCCESS")
                                        return {
                                            "success": True,
                                            "results": search_results,
                                            "total_found": len(search_results),
                                            "requested_locale": locale,
                                            "resolved_locale": resolved_locale or locale,
                                        }
                                    # Fallback to HTML search page if JSON API returned empty or failed
                                    use_json_api_warmup = False
                                    continue

                                await asyncio.wait_for(
                                    page.wait_for_selector(
                                        'ul.search-results-list',
                                        timeout=min(self.selector_timeout_ms, result_list_timeout * 1000),
                                    ),
                                    timeout=result_list_timeout,
                                )
                            except asyncio.TimeoutError:
                                log(f"Page {page_num} navigation timed out, stopping.", "WARNING")
                                break
                            except Exception as e:
                                log(f"Could not load search results on page {page_num}: {e}", "WARNING")
                                break

                            try:
                                content = await asyncio.wait_for(page.content(), timeout=10)
                            except asyncio.TimeoutError:
                                log(f"Page content retrieval timed out on page {page_num}", "WARNING")
                                break
                            
                            soup = BeautifulSoup(content, 'html.parser')
                            
                            results_on_page = _parse_forum_search_page(
                                content, self.base_url, locale
                            )
                            if not results_on_page:
                                log("No more search results found.", "INFO")
                                break

                            search_results.extend(results_on_page[: max_results - len(search_results)])
                            
                            if len(search_results) >= max_results:
                                break

                            page_num += 1

                        log(f"Found {len(search_results)} results for '{search_query}'", "SUCCESS")
                        
                        return {
                            "success": True,
                            "results": search_results,
                            "total_found": len(search_results),
                            "requested_locale": locale,
                            "resolved_locale": _extract_help_center_locale(page.url) or locale,
                        }

                    except Exception as e:
                        log(f"Forum search failed: {str(e)}", "ERROR")
                        return {
                            "success": False,
                            "results": [],
                            "total_found": 0,
                            "requested_locale": locale,
                            "resolved_locale": None,
                            "error": str(e)
                        }
                    finally:
                        if browser:
                            try:
                                await asyncio.wait_for(browser.close(), timeout=5)
                            except Exception:
                                pass
        
        try:
            return await asyncio.wait_for(_do_search(), timeout=overall_timeout)
        except asyncio.TimeoutError:
            log(f"Forum search overall timeout after {overall_timeout}s", "ERROR")
            return {
                "success": False,
                "results": [],
                "total_found": 0,
                "requested_locale": locale,
                "resolved_locale": None,
                "error": f"Forum search timed out after {overall_timeout}s"
            }

    async def read_full_forum_post(self, email: str, password: str, post_url_or_id: str, include_comments: bool = True) -> Dict[str, Any]:
        """Read a complete forum post and its comments via Zendesk JSON API."""
        try:
            async with self._forum_operation_semaphore:
                log("Starting forum post reading process via Zendesk API", "INFO")

                post_id = _extract_post_id(post_url_or_id)
                locale = _extract_locale(post_url_or_id)
                session = await self._ensure_support_session(email, password, locale=locale)

                post_payload = await self._get_support_json(session, self._get_post_api_url(post_id))
                post_record = post_payload.get('post') or {}
                user_map = {
                    user.get('id'): user.get('name')
                    for user in post_payload.get('users', [])
                    if isinstance(user, dict)
                }

                post_data = {
                    'title': post_record.get('title', 'Unknown Title'),
                    'author': user_map.get(post_record.get('author_id'), 'Unknown Author'),
                    'body': _html_to_text(post_record.get('details', '')) or 'Body not found',
                    'details': {
                        'votes': str(post_record.get('vote_sum', 0)),
                        'date': post_record.get('created_at', 'Unknown Date') or 'Unknown Date',
                        'url': post_record.get('html_url') or post_record.get('url')
                    }
                }

                comments: List[Dict[str, Any]] = []
                if include_comments:
                    page_num = 1
                    while True:
                        comments_payload = await self._get_support_json(
                            session,
                            self._get_comments_api_url(post_id, page_num)
                        )
                        comment_records = comments_payload.get('comments') or []
                        if not comment_records:
                            break

                        users = comments_payload.get('users') or []
                        user_map.update({
                            user.get('id'): user.get('name')
                            for user in users
                            if isinstance(user, dict)
                        })

                        for comment_record in comment_records:
                            comment_data = {
                                'author': user_map.get(comment_record.get('author_id'), 'Unknown'),
                                'body': _html_to_text(comment_record.get('body', '')),
                                'date': comment_record.get('created_at', 'Unknown Date') or 'Unknown Date'
                            }
                            comments.append(comment_data)

                        if not comments_payload.get('next_page'):
                            break
                        page_num += 1

                log(f"Extracted {len(comments)} comments in total.", "SUCCESS")
                return {
                    'success': True,
                    'post': post_data,
                    'comments': comments,
                    'total_comments': len(comments)
                }

        except Exception as e:
            log(f"Failed to read forum post: {str(e)}", "ERROR")
            raise

# Initialize forum client
forum_client = ForumClient()

# The main block is for testing and won't be run by the MCP server.
if __name__ == "__main__":
    print("📚 WorldQuant BRAIN Forum Functions - This script provides the ForumClient class.", file=sys.stderr)
    # Basic local smoke test if credentials are set via env.
    email = os.getenv("CREDENTIALS_EMAIL")
    password = os.getenv("CREDENTIALS_PASSWORD")
    if email and password:
        # Example article id; adjust if needed
        article_id = "36371597455127-示例文章"
        try:
            result = asyncio.run(forum_client.read_full_forum_post(email, password, article_id))
            print(result)
        except Exception as e:
            log(f"Local test failed: {e}", "ERROR")
    else:
        log("Set CREDENTIALS_EMAIL and CREDENTIALS_PASSWORD in environment to run local test.", "INFO")
