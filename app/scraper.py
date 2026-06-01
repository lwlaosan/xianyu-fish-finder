import asyncio
import json
import os
from typing import Any
from urllib.parse import urlencode

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from app.config import settings
from app.models import ItemSummary
from app.utils import format_publish_time, normalize_goofish_url, random_sleep, safe_get


SEARCH_RESULTS_API_FRAGMENT = "/h5/mtop.taobao.idlemtopsearch.pc.search/1.0/"
DETAIL_API_FRAGMENT = "h5api.m.goofish.com/h5/mtop.taobao.idle.pc.detail"


class LoginRequiredError(RuntimeError):
    pass


class RiskControlError(RuntimeError):
    pass


class StateFileError(RuntimeError):
    pass


class TaskCancelledError(RuntimeError):
    pass


async def _emit_progress(progress: Any, **payload: Any) -> None:
    if not progress:
        return
    value = progress(payload)
    if asyncio.iscoroutine(value):
        await value


def _is_login_url(url: str) -> bool:
    lowered = (url or "").lower()
    return "passport.goofish.com" in lowered or "mini_login" in lowered


def _is_search_response(response: Any) -> bool:
    request = getattr(response, "request", None)
    return (
        SEARCH_RESULTS_API_FRAGMENT in getattr(response, "url", "")
        and getattr(request, "method", "") == "POST"
    )


def _default_context_options() -> dict[str, Any]:
    return {
        "user_agent": (
            "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
        ),
        "viewport": {"width": 412, "height": 915},
        "device_scale_factor": 2.625,
        "is_mobile": True,
        "has_touch": True,
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "permissions": ["geolocation"],
        "geolocation": {"longitude": 121.4737, "latitude": 31.2304},
        "color_scheme": "light",
    }


def _build_context_overrides(snapshot: dict[str, Any]) -> dict[str, Any]:
    env = snapshot.get("env") or {}
    headers = snapshot.get("headers") or {}
    navigator = env.get("navigator") or {}
    screen = env.get("screen") or {}
    intl = env.get("intl") or {}
    overrides: dict[str, Any] = {}

    ua = headers.get("User-Agent") or headers.get("user-agent") or navigator.get("userAgent")
    if ua:
        overrides["user_agent"] = ua

    accept_language = headers.get("Accept-Language") or headers.get("accept-language")
    if accept_language:
        overrides["locale"] = accept_language.split(",")[0].strip()
    elif navigator.get("language"):
        overrides["locale"] = navigator["language"]

    if intl.get("timeZone"):
        overrides["timezone_id"] = intl["timeZone"]

    width = screen.get("width")
    height = screen.get("height")
    if isinstance(width, (int, float)) and isinstance(height, (int, float)):
        overrides["viewport"] = {"width": int(width), "height": int(height)}

    dpr = screen.get("devicePixelRatio")
    if isinstance(dpr, (int, float)):
        overrides["device_scale_factor"] = float(dpr)

    max_touch_points = navigator.get("maxTouchPoints")
    if isinstance(max_touch_points, (int, float)):
        overrides["has_touch"] = max_touch_points > 0

    return {key: value for key, value in overrides.items() if value is not None}


def _extra_headers(snapshot: dict[str, Any]) -> dict[str, str]:
    raw_headers = snapshot.get("headers") or {}
    excluded = {"cookie", "content-length"}
    return {
        str(key): str(value)
        for key, value in raw_headers.items()
        if key and str(key).lower() not in excluded and value is not None
    }


def _load_storage_state(state_file: str) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    if not os.path.exists(state_file):
        raise StateFileError(f"未找到登录态文件: {state_file}")
    try:
        with open(state_file, "r", encoding="utf-8") as file:
            state_data = json.load(file)
    except json.JSONDecodeError as exc:
        raise StateFileError(f"登录态 JSON 解析失败: {exc}") from exc

    context_options = _default_context_options()
    if isinstance(state_data, dict) and any(
        key in state_data for key in ("env", "headers", "page", "storage")
    ):
        context_options.update(_build_context_overrides(state_data))
        headers = _extra_headers(state_data)
        if headers:
            context_options["extra_http_headers"] = headers
        return {"cookies": state_data.get("cookies", [])}, context_options, state_data

    return state_data, context_options, state_data if isinstance(state_data, dict) else {}


def _iter_storage_items(value: Any) -> list[dict[str, str]]:
    if isinstance(value, dict):
        return [{"name": str(key), "value": str(item)} for key, item in value.items()]
    if isinstance(value, list):
        items = []
        for item in value:
            if isinstance(item, dict) and "name" in item and "value" in item:
                items.append({"name": str(item["name"]), "value": str(item["value"])})
        return items
    return []


def _storage_restore_script(snapshot: dict[str, Any]) -> str:
    storage = snapshot.get("storage") if isinstance(snapshot, dict) else {}
    local_items = _iter_storage_items(snapshot.get("localStorage")) + _iter_storage_items(
        storage.get("localStorage") if isinstance(storage, dict) else None
    )
    session_items = _iter_storage_items(snapshot.get("sessionStorage")) + _iter_storage_items(
        storage.get("sessionStorage") if isinstance(storage, dict) else None
    )
    payload = json.dumps(
        {"localStorage": local_items, "sessionStorage": session_items},
        ensure_ascii=False,
    )
    return f"""
    (() => {{
        const data = {payload};
        for (const item of data.localStorage || []) {{
            try {{ window.localStorage.setItem(item.name, item.value); }} catch (e) {{}}
        }}
        for (const item of data.sessionStorage || []) {{
            try {{ window.sessionStorage.setItem(item.name, item.value); }} catch (e) {{}}
        }}
    }})();
    """


async def _launch_browser(playwright: Any) -> Any:
    launch_options: dict[str, Any] = {
        "headless": settings.run_headless,
        "args": [
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
            "--no-sandbox",
            "--disable-setuid-sandbox",
        ],
    }
    if settings.browser_channel:
        return await playwright.chromium.launch(
            **launch_options,
            channel=settings.browser_channel,
        )

    try:
        return await playwright.chromium.launch(**launch_options)
    except Exception as original_error:
        for channel in ("chrome", "msedge"):
            try:
                return await playwright.chromium.launch(
                    **launch_options,
                    channel=channel,
                )
            except Exception:
                continue
        raise original_error


async def _parse_search_items(json_data: dict[str, Any]) -> list[ItemSummary]:
    parsed_items: list[ItemSummary] = []
    result_list = await safe_get(json_data, "data", "resultList", default=[])
    if not isinstance(result_list, list):
        return parsed_items

    for raw_item in result_list:
        main_data = await safe_get(raw_item, "data", "item", "main", "exContent", default={})
        click_args = await safe_get(
            raw_item, "data", "item", "main", "clickParam", "args", default={}
        )
        price_parts = await safe_get(main_data, "price", default=[])
        if isinstance(price_parts, list):
            price = "".join(
                str(part.get("text", "")) for part in price_parts if isinstance(part, dict)
            ).replace("当前价", "").strip()
        else:
            price = str(price_parts or "")
        if "万" in price:
            try:
                price = f"¥{float(price.replace('¥', '').replace('万', '')) * 10000:.0f}"
            except ValueError:
                pass

        raw_url = await safe_get(raw_item, "data", "item", "main", "targetUrl", default="")
        url = normalize_goofish_url(raw_url)
        if not url:
            continue

        parsed_items.append(
            ItemSummary(
                title=str(await safe_get(main_data, "title", default="未知标题")),
                price=price,
                area=str(await safe_get(main_data, "area", default="")),
                seller=str(await safe_get(main_data, "userNickName", default="")),
                url=url,
                item_id=str(await safe_get(main_data, "itemId", default="")),
                publish_time=format_publish_time(click_args.get("publishTime", "")),
            )
        )
    return parsed_items


async def _parse_detail(item: ItemSummary, detail_json: dict[str, Any]) -> ItemSummary:
    ret = str(await safe_get(detail_json, "ret", default=[]))
    if "FAIL_SYS_USER_VALIDATE" in ret:
        raise RiskControlError("闲鱼触发 FAIL_SYS_USER_VALIDATE 风控验证")

    item_do = await safe_get(detail_json, "data", "itemDO", default={})
    seller_do = await safe_get(detail_json, "data", "sellerDO", default={})
    desc = (
        await safe_get(item_do, "desc", default="")
        or await safe_get(item_do, "description", default="")
        or await safe_get(item_do, "title", default="")
    )

    return item.model_copy(
        update={
            "title": str(await safe_get(item_do, "title", default=item.title) or item.title),
            "description": str(desc or ""),
            "seller": str(
                await safe_get(seller_do, "nick", default=item.seller)
                or await safe_get(seller_do, "userNick", default=item.seller)
                or item.seller
            ),
        }
    )


async def search_goofish(
    keyword: str,
    *,
    max_pages: int | None = None,
    max_items: int | None = None,
    progress: Any = None,
    on_item: Any = None,
    should_stop: Any = None,
) -> tuple[list[ItemSummary], list[str]]:
    warnings: list[str] = []
    page_limit = max_pages or settings.max_pages
    item_limit = max_items or settings.max_items
    storage_state, context_options, state_snapshot = _load_storage_state(settings.state_file)

    async def check_stop() -> None:
        if not should_stop:
            return
        value = should_stop()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            raise TaskCancelledError("任务已停止。")

    async with async_playwright() as p:
        browser = await _launch_browser(p)
        context = await browser.new_context(storage_state=storage_state, **context_options)
        await context.add_init_script(
            """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
            Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh', 'en-US', 'en']});
            window.chrome = {runtime: {}, loadTimes: function() {}, csi: function() {}};
            Object.defineProperty(navigator, 'maxTouchPoints', {get: () => 5});
            """
        )
        await context.add_init_script(_storage_restore_script(state_snapshot))
        page = await context.new_page()

        try:
            await check_stop()
            await _emit_progress(
                progress,
                stage="search",
                message="正在打开闲鱼首页。",
                page=0,
                current_item=0,
                total_items=0,
                title="",
            )
            await page.goto("https://www.goofish.com/", wait_until="domcontentloaded", timeout=30000)
            await random_sleep(1, 2)
            await check_stop()
            await page.evaluate("window.scrollBy(0, Math.random() * 500 + 200)")
            await random_sleep(1, 2)

            await _emit_progress(
                progress,
                stage="search",
                message="正在读取第 1 页搜索结果。",
                page=1,
                current_item=0,
                total_items=0,
                title="",
            )
            search_url = f"https://www.goofish.com/search?{urlencode({'q': keyword})}"
            async with page.expect_response(_is_search_response, timeout=30000) as response_info:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=60000)

            if _is_login_url(page.url):
                raise LoginRequiredError("登录态失效，请重新导出闲鱼登录态 JSON。")

            await _check_risk_controls(page)
            response = await response_info.value
            all_items = await _parse_search_items(await response.json())
            await _emit_progress(
                progress,
                stage="search",
                message=f"第 1 页读取完成，累计 {len(all_items)} 个候选商品。",
                page=1,
                current_item=0,
                total_items=len(all_items),
                title="",
            )

            for page_num in range(2, page_limit + 1):
                await check_stop()
                if len(all_items) >= item_limit:
                    break
                next_button = page.locator(
                    "button[class*='search-pagination-arrow-container']"
                    ":has([class*='search-pagination-arrow-right']):not([disabled])"
                ).first
                if not await next_button.count():
                    break
                try:
                    await _emit_progress(
                        progress,
                        stage="search",
                        message=f"正在读取第 {page_num} 页搜索结果。",
                        page=page_num,
                        current_item=0,
                        total_items=len(all_items),
                        title="",
                    )
                    async with page.expect_response(_is_search_response, timeout=20000) as next_info:
                        await next_button.scroll_into_view_if_needed()
                        await next_button.click(timeout=10000)
                        await random_sleep(2, 4)
                    next_response = await next_info.value
                    all_items.extend(await _parse_search_items(await next_response.json()))
                    await _emit_progress(
                        progress,
                        stage="search",
                        message=f"第 {page_num} 页读取完成，累计 {len(all_items)} 个候选商品。",
                        page=page_num,
                        current_item=0,
                        total_items=len(all_items),
                        title="",
                    )
                except PlaywrightTimeoutError:
                    warnings.append(f"第 {page_num} 页搜索响应超时，已停止翻页。")
                    break

            deduped: list[ItemSummary] = []
            seen_urls: set[str] = set()
            for item in all_items:
                if item.url in seen_urls:
                    continue
                seen_urls.add(item.url)
                deduped.append(item)
                if len(deduped) >= item_limit:
                    break

            detailed_items: list[ItemSummary] = []
            for index, item in enumerate(deduped, start=1):
                await check_stop()
                await _emit_progress(
                    progress,
                    stage="detail",
                    message=f"正在读取第 {index}/{len(deduped)} 个商品详情。",
                    current_item=index,
                    total_items=len(deduped),
                    title=item.title,
                )
                detail_page = await context.new_page()
                try:
                    async with detail_page.expect_response(
                        lambda response: DETAIL_API_FRAGMENT in response.url,
                        timeout=25000,
                    ) as detail_info:
                        await detail_page.goto(
                            item.url,
                            wait_until="domcontentloaded",
                            timeout=25000,
                        )
                    detail_response = await detail_info.value
                    if detail_response.ok:
                        detail_item = await _parse_detail(item, await detail_response.json())
                    else:
                        warnings.append(f"详情接口返回异常: {item.title}")
                        detail_item = item
                except PlaywrightTimeoutError:
                    warnings.append(f"详情页超时，已保留基础信息: {item.title}")
                    detail_item = item
                finally:
                    await detail_page.close()

                detailed_items.append(detail_item)
                if on_item:
                    value = on_item(detail_item, index, len(deduped))
                    if asyncio.iscoroutine(value):
                        await value
                await check_stop()
                await random_sleep(2, 4)

            return detailed_items, warnings
        finally:
            await browser.close()


async def _check_risk_controls(page: Any) -> None:
    for selector, reason in [
        ("div.baxia-dialog-mask", "检测到 baxia-dialog 风控验证"),
        ("div.J_MIDDLEWARE_FRAME_WIDGET", "检测到 J_MIDDLEWARE_FRAME_WIDGET 风控验证"),
    ]:
        locator = page.locator(selector)
        try:
            await locator.wait_for(state="visible", timeout=2000)
            raise RiskControlError(reason)
        except PlaywrightTimeoutError:
            pass
