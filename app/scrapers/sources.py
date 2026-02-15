from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional
from datetime import datetime, timedelta
import hashlib
import asyncio
import re

from playwright.async_api import async_playwright, Page, Browser
from bs4 import BeautifulSoup

from app.config import settings


@dataclass
class ScrapedJob:
    url: str
    title: str
    company: Optional[str]
    description: Optional[str]
    location: Optional[str]
    salary_raw: Optional[str]
    source: str
    posted_date: Optional[datetime] = None
    posted_text: Optional[str] = None
    
    @property
    def url_hash(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()


class BaseScraper(ABC):
    source_name: str = "base"
    
    def __init__(self):
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self._playwright = None
        self.max_jobs = settings.max_jobs_per_source
    
    async def __aenter__(self):
        self._playwright = await async_playwright().start()
        self.browser = await self._playwright.chromium.launch(
            headless=True,
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']
        )
        self.page = await self.browser.new_page()
        await self.page.set_extra_http_headers({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept-Language': 'es-CO,es;q=0.9'
        })
        return self
    
    async def __aexit__(self, *args):
        if self.browser:
            await self.browser.close()
        if self._playwright:
            await self._playwright.stop()
    
    def parse_relative_date(self, text: str) -> Optional[datetime]:
        if not text:
            return None
        text = text.lower().strip()
        now = datetime.now()
        
        if 'hace' in text or 'ago' in text:
            nums = re.findall(r'\d+', text)
            num = int(nums[0]) if nums else 1
            if 'hora' in text or 'hour' in text:
                return now - timedelta(hours=num)
            elif 'día' in text or 'dia' in text or 'day' in text:
                return now - timedelta(days=num)
            elif 'semana' in text or 'week' in text:
                return now - timedelta(weeks=num)
        elif 'ayer' in text or 'yesterday' in text:
            return now - timedelta(days=1)
        elif 'hoy' in text or 'today' in text:
            return now
        return None
    
    @abstractmethod
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        pass


class LinkedInScraper(BaseScraper):
    source_name = "linkedin"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        all_jobs = []
        for role in roles[:3]:
            jobs = await self._search_single(role)
            all_jobs.extend(jobs)
            await asyncio.sleep(2)
        
        seen = set()
        unique = [j for j in all_jobs if j.url not in seen and not seen.add(j.url)]
        return unique[:self.max_jobs]
    
    async def _search_single(self, role: str) -> List[ScrapedJob]:
        jobs = []
        # Colombia + últimas 24h
        search_url = f"https://www.linkedin.com/jobs/search/?keywords={role}&location=Colombia&geoId=100876405&f_TPR=r86400&sortBy=DD"
        
        try:
            print(f"🔍 LinkedIn: {role}")
            await self.page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)
            await self.page.evaluate("window.scrollTo(0, 1000)")
            await asyncio.sleep(1)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('div.base-card, div.job-search-card'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('h3.base-search-card__title, h3')
        link_elem = card.select_one('a.base-card__full-link')
        if not title_elem or not link_elem:
            return None
        
        return ScrapedJob(
            url=link_elem.get('href', ''),
            title=title_elem.get_text(strip=True),
            company=card.select_one('h4.base-search-card__subtitle').get_text(strip=True) if card.select_one('h4.base-search-card__subtitle') else None,
            location=card.select_one('span.job-search-card__location').get_text(strip=True) if card.select_one('span.job-search-card__location') else None,
            description=None,
            salary_raw=None,
            source=self.source_name,
            posted_text=card.select_one('time').get_text(strip=True) if card.select_one('time') else None
        )


class MagnetoScraper(BaseScraper):
    source_name = "magneto"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        all_jobs = []
        for role in roles[:2]:
            jobs = await self._search_single(role)
            all_jobs.extend(jobs)
            await asyncio.sleep(2)
        
        seen = set()
        return [j for j in all_jobs if j.url not in seen and not seen.add(j.url)][:self.max_jobs]
    
    async def _search_single(self, role: str) -> List[ScrapedJob]:
        jobs = []
        search_url = f"https://www.magneto365.com/co/empleos?search={role}"
        
        try:
            print(f"🔍 Magneto: {role}")
            await self.page.goto(search_url, wait_until="networkidle", timeout=30000)
            await asyncio.sleep(3)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('div[class*="JobCard"], article[class*="job"], a[href*="/co/empleos/"]'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('h2, h3, [class*="title"]')
        link = card.get('href') or (card.select_one('a').get('href') if card.select_one('a') else None)
        
        if not title_elem or not link:
            return None
        
        if not link.startswith('http'):
            link = 'https://www.magneto365.com' + link
        
        company_elem = card.select_one('[class*="company"], [class*="empresa"]')
        location_elem = card.select_one('[class*="location"], [class*="ciudad"]')
        
        return ScrapedJob(
            url=link,
            title=title_elem.get_text(strip=True),
            company=company_elem.get_text(strip=True) if company_elem else None,
            location=location_elem.get_text(strip=True) if location_elem else None,
            description=None,
            salary_raw=None,
            source=self.source_name
        )


class ISAScraper(BaseScraper):
    source_name = "isa"
    base_url = "https://www.magneto365.com/co/empresas/isa/empleos"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"🔍 ISA (Magneto)")
            await self.page.goto(self.base_url, wait_until="networkidle", timeout=30000)
            await asyncio.sleep(3)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('div[class*="JobCard"], article, a[href*="/empleos/"]'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs[:self.max_jobs]
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('h2, h3, [class*="title"]')
        link = card.get('href') or (card.select_one('a').get('href') if card.select_one('a') else None)
        
        if not title_elem or not link:
            return None
        
        if not link.startswith('http'):
            link = 'https://www.magneto365.com' + link
        
        return ScrapedJob(
            url=link,
            title=title_elem.get_text(strip=True),
            company="ISA",
            location=None,
            description=None,
            salary_raw=None,
            source=self.source_name
        )


class GrupoArgosScraper(BaseScraper):
    source_name = "grupo_argos"
    base_url = "https://jobs.grupoargos.com/Argos/search/?q=&locationsearch="
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"🔍 Grupo Argos")
            await self.page.goto(self.base_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('tr.data-row, div.job-item, li.job-listing'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs[:self.max_jobs]
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('a.jobTitle-link, span.jobTitle, td.colTitle a')
        if not title_elem:
            return None
        
        link = title_elem.get('href', '')
        if link and not link.startswith('http'):
            link = 'https://jobs.grupoargos.com' + link
        
        location_elem = card.select_one('span.jobLocation, td.colLocation')
        
        return ScrapedJob(
            url=link,
            title=title_elem.get_text(strip=True),
            company="Grupo Argos",
            location=location_elem.get_text(strip=True) if location_elem else None,
            description=None,
            salary_raw=None,
            source=self.source_name
        )


class HatchScraper(BaseScraper):
    source_name = "hatch"
    base_url = "https://hbcp.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/es/sites/CX_1/jobs?mode=location"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"🔍 Hatch")
            await self.page.goto(self.base_url, wait_until="networkidle", timeout=45000)
            await asyncio.sleep(5)  # Oracle tarda en cargar
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('div[class*="job-card"], li[class*="job"], div[class*="requisition"]'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs[:self.max_jobs]
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('a[class*="title"], h2, h3')
        if not title_elem:
            return None
        
        link = title_elem.get('href', '')
        if link and not link.startswith('http'):
            link = 'https://hbcp.fa.us2.oraclecloud.com' + link
        
        location_elem = card.select_one('[class*="location"]')
        
        return ScrapedJob(
            url=link,
            title=title_elem.get_text(strip=True),
            company="Hatch",
            location=location_elem.get_text(strip=True) if location_elem else None,
            description=None,
            salary_raw=None,
            source=self.source_name
        )


class SiemensScraper(BaseScraper):
    source_name = "siemens"
    base_url = "https://jobs.siemens.com/en_US/externaljobs/SearchJobs/?42386=%5B812059%5D&42386_format=17546&listFilterMode=1"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"🔍 Siemens Colombia")
            await self.page.goto(self.base_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('li.job-tile, div.job-item, article.job'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs[:self.max_jobs]
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('a.job-title, h2 a, h3 a')
        if not title_elem:
            return None
        
        link = title_elem.get('href', '')
        if link and not link.startswith('http'):
            link = 'https://jobs.siemens.com' + link
        
        location_elem = card.select_one('[class*="location"], span.job-location')
        
        return ScrapedJob(
            url=link,
            title=title_elem.get_text(strip=True),
            company="Siemens",
            location=location_elem.get_text(strip=True) if location_elem else "Colombia",
            description=None,
            salary_raw=None,
            source=self.source_name
        )


class ComputrabajoScraper(BaseScraper):
    source_name = "computrabajo"
    base_url = "https://www.computrabajo.com.co"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        all_jobs = []
        city = "medellin"
        
        for role in roles[:2]:
            jobs = await self._search_single(role, city)
            all_jobs.extend(jobs)
            await asyncio.sleep(3)
        
        seen = set()
        return [j for j in all_jobs if j.url not in seen and not seen.add(j.url)][:self.max_jobs]
    
    async def _search_single(self, role: str, city: str) -> List[ScrapedJob]:
        jobs = []
        role_slug = role.lower().replace(" ", "-")
        search_url = f"{self.base_url}/trabajo-de-{role_slug}-en-{city}"
        
        try:
            print(f"🔍 Computrabajo: {role}")
            await self.page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            # Intentar varios selectores
            cards = soup.select('article.box_offer, div.bRS, div.job_seen_beacon, a[href*="oferta-de-trabajo"]')
            
            for card in cards[:self.max_jobs]:
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"   ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"   ❌ Error: {e}")
        return jobs
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = card.select_one('a.js-o-link, h2 a, a[href*="oferta-de-trabajo"]')
        if not title_elem:
            return None
        
        title = title_elem.get_text(strip=True)
        url = title_elem.get('href', '')
        if not url.startswith('http'):
            url = self.base_url + url
        
        company_elem = card.select_one('a[href*="/empresa/"], p.fs16 a')
        salary_elem = None
        for elem in card.select('span, p'):
            if '$' in elem.get_text():
                salary_elem = elem
                break
        
        return ScrapedJob(
            url=url,
            title=title,
            company=company_elem.get_text(strip=True) if company_elem else None,
            location="Colombia",
            description=None,
            salary_raw=salary_elem.get_text(strip=True) if salary_elem else None,
            source=self.source_name
        )


def get_scrapers() -> List[BaseScraper]:
    """Retorna todos los scrapers activos"""
    return [
        LinkedInScraper(),
        MagnetoScraper(),
        ISAScraper(),
        GrupoArgosScraper(),
        HatchScraper(),
        SiemensScraper(),
        ComputrabajoScraper(),
    ]
