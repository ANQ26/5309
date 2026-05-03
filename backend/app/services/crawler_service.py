from typing import List, Dict, Any, Optional, Set
import asyncio
import aiohttp
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
import trafilatura
from loguru import logger
from datetime import datetime

from app.config import settings


class CrawlerService:
    def __init__(self):
        self.timeout = aiohttp.ClientTimeout(total=settings.CRAWLER_TIMEOUT)
        self.headers = {
            "User-Agent": settings.CRAWLER_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        self.semaphore = asyncio.Semaphore(5)

    async def fetch_url(self, session: aiohttp.ClientSession, url: str) -> Optional[str]:
        try:
            async with self.semaphore:
                async with session.get(
                    url,
                    headers=self.headers,
                    timeout=self.timeout,
                    allow_redirects=True,
                ) as response:
                    if response.status == 200:
                        content_type = response.headers.get("Content-Type", "")
                        if "text/html" in content_type or "application/xhtml+xml" in content_type:
                            return await response.text()
                    return None
        except Exception as e:
            logger.warning(f"获取URL失败 {url}: {e}")
            return None

    def extract_content(self, html: str, url: str) -> Dict[str, Any]:
        result = {
            "title": "",
            "content": "",
            "excerpt": "",
            "date": None,
            "author": None,
            "source_url": url,
        }

        try:
            extracted = trafilatura.extract(
                html,
                include_links=False,
                include_images=False,
                output_format="json",
                url=url,
            )

            if extracted:
                import json

                data = json.loads(extracted)
                result["title"] = data.get("title", "")
                result["content"] = data.get("text", "")
                result["excerpt"] = data.get("excerpt", "")
                result["date"] = data.get("date")
                result["author"] = data.get("author")
                if result["content"]:
                    return result
        except Exception as e:
            logger.debug(f"Trafilatura提取失败 {url}: {e}")

        try:
            soup = BeautifulSoup(html, "html.parser")

            if not result["title"]:
                title_tag = soup.find("title")
                if title_tag:
                    result["title"] = title_tag.get_text(strip=True)

            if not result["content"]:
                for unwanted in soup(["script", "style", "nav", "header", "footer", "aside"]):
                    unwanted.decompose()

                content_tags = soup.find_all(["article", "main", "div", "section"])
                best_content = ""
                for tag in content_tags:
                    text = tag.get_text(separator="\n", strip=True)
                    if len(text) > len(best_content):
                        best_content = text

                if not best_content:
                    best_content = soup.get_text(separator="\n", strip=True)

                result["content"] = best_content

            if not result["excerpt"] and len(result["content"]) > 200:
                result["excerpt"] = result["content"][:200] + "..."

        except Exception as e:
            logger.error(f"BeautifulSoup提取失败 {url}: {e}")

        return result

    def extract_links(self, html: str, base_url: str, keywords: Optional[List[str]] = None) -> List[str]:
        links = set()

        try:
            soup = BeautifulSoup(html, "html.parser")

            base_domain = urlparse(base_url).netloc

            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"]

                if href.startswith("javascript:") or href.startswith("mailto:") or href.startswith("#"):
                    continue

                try:
                    full_url = urljoin(base_url, href)
                    parsed_url = urlparse(full_url)

                    if parsed_url.netloc != base_domain:
                        continue

                    if parsed_url.scheme not in ["http", "https"]:
                        continue

                    normalized_url = self._normalize_url(full_url)

                    if keywords:
                        if not any(
                            kw.lower() in normalized_url.lower()
                            or kw.lower() in a_tag.get_text(strip=True).lower()
                            for kw in keywords
                        ):
                            continue

                    links.add(normalized_url)
                except Exception:
                    continue

        except Exception as e:
            logger.error(f"提取链接失败: {e}")

        return list(links)

    def _normalize_url(self, url: str) -> str:
        parsed = urlparse(url)
        normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if parsed.query:
            normalized += f"?{parsed.query}"
        return normalized.rstrip("/")

    async def crawl(
        self,
        start_url: str,
        max_depth: int = 3,
        keywords: Optional[List[str]] = None,
        progress_callback: Optional[callable] = None,
    ) -> List[Dict[str, Any]]:
        visited: Set[str] = set()
        results: List[Dict[str, Any]] = []
        queue: asyncio.Queue = asyncio.Queue()

        await queue.put((start_url, 0))
        visited.add(self._normalize_url(start_url))

        async def worker(session: aiohttp.ClientSession):
            while True:
                try:
                    url, depth = await asyncio.wait_for(queue.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    break

                normalized_url = self._normalize_url(url)
                if normalized_url in visited and depth > 0:
                    queue.task_done()
                    continue

                visited.add(normalized_url)

                if progress_callback:
                    await progress_callback(
                        crawled=len(results),
                        queued=queue.qsize(),
                        total=len(visited),
                    )

                html = await self.fetch_url(session, url)
                if html is None:
                    queue.task_done()
                    continue

                content_data = self.extract_content(html, url)
                if content_data["content"] and len(content_data["content"]) > 100:
                    content_data["depth"] = depth
                    content_data["crawled_at"] = datetime.utcnow().isoformat()
                    results.append(content_data)
                    logger.info(f"已抓取: {url} (深度: {depth}, 内容长度: {len(content_data['content'])})")

                if depth < max_depth:
                    links = self.extract_links(html, url, keywords)
                    for link in links:
                        normalized_link = self._normalize_url(link)
                        if normalized_link not in visited:
                            visited.add(normalized_link)
                            await queue.put((link, depth + 1))

                queue.task_done()

        async with aiohttp.ClientSession() as session:
            workers = [asyncio.create_task(worker(session)) for _ in range(3)]

            await queue.join()

            for w in workers:
                w.cancel()
            try:
                await asyncio.gather(*workers, return_exceptions=True)
            except asyncio.CancelledError:
                pass

        logger.info(f"抓取完成: 共 {len(results)} 个页面")
        return results

    async def crawl_single(self, url: str) -> Optional[Dict[str, Any]]:
        async with aiohttp.ClientSession() as session:
            html = await self.fetch_url(session, url)
            if html is None:
                return None

            content_data = self.extract_content(html, url)
            content_data["crawled_at"] = datetime.utcnow().isoformat()

            return content_data if content_data["content"] else None


crawler_service = CrawlerService()
