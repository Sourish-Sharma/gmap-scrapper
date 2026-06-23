#!/usr/bin/env python3

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import random
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote_plus, unquote

from playwright.async_api import (
    BrowserContext,
    Page,
    async_playwright,
    TimeoutError as PlaywrightTimeoutError,
)
from playwright_stealth import Stealth


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--query", default="Restaurants in Mumbai")
    p.add_argument("--headless", default="true", choices=["true", "false"])
    p.add_argument("--concurrency", type=int, default=5)
    p.add_argument("--max-retries", type=int, default=3)
    p.add_argument("--output-dir", default="output")
    p.add_argument("--max-reviews", type=int, default=5)
    p.add_argument("--save-per-business", default="false", choices=["true", "false"])
    return p.parse_args()


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/123.0.0.0 Safari/537.36",
]

VIEWPORTS = [
    {"width": 1280, "height": 800},
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1920, "height": 1080},
]


@dataclass
class BusinessLead:
    business_name: str = ""
    phone: str = ""
    address: str = ""
    rating: str = ""
    reviews_count: str = ""
    reviews: List[str] = field(default_factory=list)
    images: List[str] = field(default_factory=list)
    category: str = ""
    website: str = ""
    status: str = ""
    maps_url: str = ""

    def is_valid(self) -> bool:
        return bool(self.business_name and self.maps_url)


def setup_logging(output_dir: Path, timestamp: str) -> logging.Logger:
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / f"scraper_{timestamp}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)-8s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_path, encoding="utf-8"),
        ],
    )
    return logging.getLogger("gmaps_scraper")


def clean_text(raw: Optional[str]) -> str:
    if not raw:
        return ""
    raw = re.sub(r"\s+", " ", raw.strip())
    return re.sub(r"[\x00-\x1f\x7f]", "", raw)


def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()


async def random_delay(min_s: float = 0.5, max_s: float = 2.0) -> None:
    await asyncio.sleep(random.uniform(min_s, max_s))


async def simulate_human_behavior(page: Page) -> None:
    try:
        await page.mouse.move(random.randint(100, 800), random.randint(100, 600), steps=5)
        await page.mouse.wheel(0, random.choice([-200, 200, 400]))
        await random_delay(0.3, 1.0)
    except Exception:
        pass


async def safe_get_text(page: Page, selectors: List[str], timeout: int = 1500) -> str:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            await loc.wait_for(state="attached", timeout=timeout)
            text = await loc.inner_text()
            if text and text.strip():
                return clean_text(text)
        except Exception:
            continue
    return ""


async def safe_get_attr(page: Page, selectors: List[str], attr: str, timeout: int = 1500) -> str:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            await loc.wait_for(state="attached", timeout=timeout)
            val = await loc.get_attribute(attr)
            if val and val.strip():
                return clean_text(val)
        except Exception:
            continue
    return ""


class LeadWriter:
    CSV_COLUMNS = [
        "business_name", "phone", "address", "rating",
        "reviews_count", "reviews", "images",
        "category", "website", "status", "maps_url",
    ]

    def __init__(self, out_dir: Path, timestamp: str, save_per_business: bool) -> None:
        self.csv_path = out_dir / f"leads_{timestamp}.csv"
        self.json_path = out_dir / f"leads_{timestamp}.json"
        self.data_dir = out_dir / "data"
        self.save_per_business = save_per_business

        if save_per_business:
            self.data_dir.mkdir(parents=True, exist_ok=True)

        self._lock = asyncio.Lock()
        self._count = 0
        self._csv_hdr = False
        self.json_path.write_text("[\n", encoding="utf-8")

    async def write(self, lead: BusinessLead) -> None:
        async with self._lock:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self.CSV_COLUMNS)
                if not self._csv_hdr:
                    writer.writeheader()
                    self._csv_hdr = True
                row = asdict(lead)
                row["reviews"] = " | ".join(lead.reviews)
                row["images"] = " | ".join(lead.images)
                writer.writerow(row)

            record = json.dumps(asdict(lead), ensure_ascii=False, indent=2)
            indented = "\n".join("  " + ln for ln in record.splitlines())

            with open(self.json_path, "a", encoding="utf-8") as f:
                if self._count > 0:
                    f.write(",\n")
                f.write(indented)

            if self.save_per_business:
                name = sanitize_filename(lead.business_name) or f"lead_{self._count}"
                path = self.data_dir / f"{name}.json"
                with open(path, "w", encoding="utf-8") as pb:
                    json.dump(asdict(lead), pb, ensure_ascii=False, indent=2)

            self._count += 1

    def finalize(self) -> None:
        with open(self.json_path, "a", encoding="utf-8") as f:
            f.write("\n]\n")

    @property
    def count(self) -> int:
        return self._count


async def scroll_results(page: Page, log: logging.Logger, max_attempts: int = 50) -> None:
    prev_count = 0
    stable_rounds = 0

    for attempt in range(1, max_attempts + 1):
        anchors = await page.locator('a[href*="/maps/place/"]').all()
        current_count = len(anchors)

        log.info(f"Scroll {attempt}/{max_attempts}: {current_count}")

        if current_count == prev_count:
            stable_rounds += 1
            if stable_rounds >= 6:
                break
        else:
            stable_rounds = 0
            prev_count = current_count

        await page.mouse.wheel(0, 1500)
        await random_delay(1.5, 3.0)


async def parse_images(page: Page, max_images: int = 3) -> List[str]:
    images = []
    els = await page.locator("img[src*='googleusercontent.com']").all()

    for el in els:
        try:
            src = await el.get_attribute("src")
            if not src:
                continue
            if any(bad in src for bad in ["w36-h36", "w20-h20", "/a/", "mapfiles"]):
                continue
            src = re.sub(r'=w\d+-h\d+.*$', '=w800-h600-k-no', src)
            if src not in images:
                images.append(src)
            if len(images) >= max_images:
                break
        except Exception:
            continue

    return images


async def parse_reviews(page: Page, max_reviews: int = 5) -> List[str]:
    reviews = []

    try:
        btn = page.locator('button[aria-label*="Reviews"]').first
        if await btn.is_visible():
            await btn.click()
            await random_delay(1.5, 3.0)
    except Exception:
        return reviews

    try:
        await page.locator("div.jftiEf").first.wait_for(timeout=5000)
    except PlaywrightTimeoutError:
        return reviews

    for _ in range(4):
        els = await page.locator("span.wiI7pd").all()
        for el in els:
            try:
                txt = clean_text(await el.inner_text())
                if txt and len(txt) > 30 and txt not in reviews:
                    reviews.append(txt)
            except Exception:
                continue

        if len(reviews) >= 3:
            break

        await page.mouse.wheel(0, 1000)
        await random_delay(1.0, 2.0)

    return reviews[:max_reviews]


async def scrape_listing(context, url, semaphore, writer, index, total, args, log, failed):
    async with semaphore:
        for attempt in range(1, args.max_retries + 1):
            page = await context.new_page()
            try:
                await Stealth().apply_stealth_async(page)
                await page.route("**/*.{png,jpg,jpeg,webp,svg,mp4}", lambda r: r.abort())

                log.info(f"[{index}/{total}] {url[:60]}")
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)

                lead = BusinessLead(maps_url=url)

                lead.business_name = await safe_get_text(page, ["h1"])
                if not lead.business_name:
                    raise RuntimeError("No title")

                lead.rating = await safe_get_text(page, ["span[aria-hidden='true']"])
                lead.category = await safe_get_text(page, ["button"])

                lead.address = await safe_get_text(page, ["button[data-item-id='address']"])
                lead.phone = await safe_get_text(page, ["button[data-item-id^='phone']"])

                raw_site = await safe_get_attr(page, ["a"], "href")
                if raw_site and "google.com/url" in raw_site:
                    m = re.search(r"[?&]q=([^&]+)", raw_site)
                    lead.website = unquote(m.group(1)) if m else raw_site
                else:
                    lead.website = raw_site

                lead.images = await parse_images(page)
                lead.reviews = await parse_reviews(page, args.max_reviews)

                if not lead.is_valid():
                    failed.append({"url": url, "reason": "invalid"})
                    return

                await writer.write(lead)
                return

            except Exception as e:
                if attempt == args.max_retries:
                    failed.append({"url": url, "reason": str(e)})
                else:
                    await random_delay(2 ** attempt, 2 ** attempt + 1)

            finally:
                await page.close()


async def main():
    args = parse_args()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.output_dir)

    log = setup_logging(out_dir, ts)
    writer = LeadWriter(out_dir, ts, args.save_per_business == "true")
    failed = []

    search_url = f"https://www.google.com/maps/search/{quote_plus(args.query)}"

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=args.headless == "true")

        ctx = await browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            viewport=random.choice(VIEWPORTS),
        )

        page = await ctx.new_page()
        await Stealth().apply_stealth_async(page)

        await page.goto(search_url)
        await scroll_results(page, log)

        anchors = await page.locator('a[href*="/maps/place/"]').all()
        urls = list({await a.get_attribute("href") for a in anchors if await a.get_attribute("href")})

        sem = asyncio.Semaphore(args.concurrency)

        tasks = [
            scrape_listing(ctx, url, sem, writer, i + 1, len(urls), args, log, failed)
            for i, url in enumerate(urls)
        ]

        await asyncio.gather(*tasks)

        await browser.close()

    writer.finalize()


if __name__ == "__main__":
    asyncio.run(main())