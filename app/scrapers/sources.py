from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional
from datetime import datetime, timedelta
import hashlib
import asyncio
import re
import random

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
        self.timeout = settings.scraper_timeout
        self.retries = settings.scraper_retries
    
    async def __aenter__(self):
        self._playwright = await async_playwright().start()
        self.browser = await self._playwright.chromium.launch(
            headless=True,
            args=['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
                  '--disable-web-security', '--disable-features=IsolateOrigins']
        )
        context = await self.browser.new_context(
            user_agent=self._random_user_agent(),
            locale='es-CO',
            timezone_id='America/Bogota',
            viewport={'width': 1366, 'height': 768},
        )
        self.page = await context.new_page()
        
        # Bloquear recursos pesados para acelerar
        await self.page.route("**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf,ico}", 
                              lambda route: route.abort())
        return self
    
    async def __aexit__(self, *args):
        if self.browser:
            await self.browser.close()
        if self._playwright:
            await self._playwright.stop()
    
    def _random_user_agent(self) -> str:
        agents = [
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0',
        ]
        return random.choice(agents)
    
    async def _safe_goto(self, url: str, wait_until: str = "domcontentloaded") -> bool:
        """Navega con reintentos."""
        for attempt in range(self.retries + 1):
            try:
                await self.page.goto(url, wait_until=wait_until, timeout=self.timeout)
                await asyncio.sleep(random.uniform(1.5, 3.0))
                return True
            except Exception as e:
                if attempt < self.retries:
                    wait = (attempt + 1) * 2
                    print(f"      ⚠ Reintento {attempt + 1} en {wait}s: {str(e)[:60]}")
                    await asyncio.sleep(wait)
                else:
                    print(f"      ❌ Falló después de {self.retries + 1} intentos: {str(e)[:60]}")
                    return False
    
    async def _scroll_page(self, times: int = 3):
        """Scroll progresivo para cargar contenido lazy."""
        for i in range(times):
            await self.page.evaluate(f"window.scrollTo(0, document.body.scrollHeight * {(i+1)/times})")
            await asyncio.sleep(0.8)
    
    async def _fetch_description(self, url: str) -> Optional[str]:
        """Obtiene la descripción detallada de una oferta visitando su página."""
        if not settings.fetch_descriptions or not url or not url.startswith('http'):
            return None
        
        try:
            page = await self.browser.new_page()
            await page.set_extra_http_headers({'User-Agent': self._random_user_agent()})
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            await asyncio.sleep(1.5)
            
            content = await page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            # Remover scripts, styles, nav, footer
            for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'iframe']):
                tag.decompose()
            
            # Buscar contenedores típicos de descripción
            desc_selectors = [
                '[class*="description"]', '[class*="descripcion"]',
                '[class*="job-detail"]', '[class*="vacancy"]',
                '[class*="content"]', 'article', 'main',
                '[id*="description"]', '[id*="detail"]',
            ]
            
            for selector in desc_selectors:
                elem = soup.select_one(selector)
                if elem:
                    text = elem.get_text(separator=' ', strip=True)
                    if len(text) > 100:
                        await page.close()
                        return text[:3000]
            
            # Fallback: texto del body
            body_text = soup.get_text(separator=' ', strip=True)
            await page.close()
            return body_text[:2000] if len(body_text) > 100 else None
            
        except Exception as e:
            return None
    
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
            elif 'mes' in text or 'month' in text:
                return now - timedelta(days=num * 30)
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
            await asyncio.sleep(random.uniform(2, 4))
        
        seen = set()
        unique = [j for j in all_jobs if j.url not in seen and not seen.add(j.url)]
        
        # Fetch descriptions para las primeras ofertas
        if settings.fetch_descriptions:
            for job in unique[:5]:
                desc = await self._fetch_description(job.url)
                if desc:
                    job.description = desc
                await asyncio.sleep(1)
        
        return unique[:self.max_jobs]
    
    async def _search_single(self, role: str) -> List[ScrapedJob]:
        jobs = []
        search_url = f"https://www.linkedin.com/jobs/search/?keywords={role}&location=Colombia&geoId=100876405&f_TPR=r604800&sortBy=DD"
        
        try:
            print(f"   🔍 LinkedIn: {role}")
            if not await self._safe_goto(search_url):
                return jobs
            
            await self._scroll_page(3)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            # Múltiples selectores por si cambian
            selectors = [
                'div.base-card',
                'div.job-search-card',
                'li.result-card',
                'div[data-entity-urn*="jobPosting"]',
            ]
            
            cards = []
            for sel in selectors:
                cards = soup.select(sel)
                if cards:
                    break
            
            for card in cards[:self.max_jobs]:
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
        return jobs
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        # Buscar título con múltiples selectores
        title_elem = (
            card.select_one('h3.base-search-card__title') or
            card.select_one('h3') or
            card.select_one('[class*="title"]')
        )
        link_elem = (
            card.select_one('a.base-card__full-link') or
            card.select_one('a[href*="linkedin.com/jobs"]') or
            card.select_one('a')
        )
        
        if not title_elem or not link_elem:
            return None
        
        url = link_elem.get('href', '')
        if not url.startswith('http'):
            return None
        
        # Limpiar URL de tracking params
        url = url.split('?')[0] if '?' in url else url
        
        company = None
        for sel in ['h4.base-search-card__subtitle', 'h4', '[class*="subtitle"]', '[class*="company"]']:
            elem = card.select_one(sel)
            if elem:
                company = elem.get_text(strip=True)
                break
        
        location = None
        for sel in ['span.job-search-card__location', '[class*="location"]']:
            elem = card.select_one(sel)
            if elem:
                location = elem.get_text(strip=True)
                break
        
        posted = None
        time_elem = card.select_one('time')
        if time_elem:
            posted = time_elem.get('datetime') or time_elem.get_text(strip=True)
        
        return ScrapedJob(
            url=url,
            title=title_elem.get_text(strip=True),
            company=company,
            location=location,
            description=None,
            salary_raw=None,
            source=self.source_name,
            posted_text=posted,
        )


class ComputrabajoScraper(BaseScraper):
    source_name = "computrabajo"
    base_url = "https://www.computrabajo.com.co"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        all_jobs = []
        
        for role in roles[:3]:
            for city in cities[:2]:
                jobs = await self._search_single(role, city)
                all_jobs.extend(jobs)
                await asyncio.sleep(random.uniform(2, 4))
        
        seen = set()
        unique = [j for j in all_jobs if j.url not in seen and not seen.add(j.url)]
        
        if settings.fetch_descriptions:
            for job in unique[:5]:
                desc = await self._fetch_description(job.url)
                if desc:
                    job.description = desc
                await asyncio.sleep(1)
        
        return unique[:self.max_jobs]
    
    async def _search_single(self, role: str, city: str) -> List[ScrapedJob]:
        jobs = []
        city_slug = city.lower().replace("í", "i").replace("á", "a").replace("é", "e").replace("ó", "o").replace("ú", "u").replace(" ", "-")
        role_slug = role.lower().replace(" ", "-")
        
        # Intentar múltiples formatos de URL
        urls = [
            f"{self.base_url}/trabajo-de-{role_slug}-en-{city_slug}",
            f"{self.base_url}/trabajo-de-{role_slug}",
        ]
        
        for search_url in urls:
            try:
                print(f"   🔍 Computrabajo: {role} en {city}")
                if not await self._safe_goto(search_url):
                    continue
                
                await self._scroll_page(2)
                content = await self.page.content()
                soup = BeautifulSoup(content, 'html.parser')
                
                # Múltiples selectores
                selectors = [
                    'article.box_offer',
                    'div.bRS',
                    'div.job_seen_beacon',
                    'a[href*="oferta-de-trabajo"]',
                    'div[class*="offer"]',
                    'article[class*="job"]',
                ]
                
                cards = []
                for sel in selectors:
                    cards = soup.select(sel)
                    if cards:
                        break
                
                for card in cards[:self.max_jobs]:
                    job = self._parse_card(card)
                    if job:
                        jobs.append(job)
                
                if jobs:
                    print(f"      ✅ {len(jobs)} ofertas")
                    break
                    
            except Exception as e:
                print(f"      ❌ Error: {str(e)[:80]}")
        
        if not jobs:
            print(f"      ⚠ 0 ofertas encontradas")
        return jobs
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = (
            card.select_one('a.js-o-link') or
            card.select_one('h2 a') or
            card.select_one('a[href*="oferta-de-trabajo"]') or
            card.select_one('a[class*="title"]')
        )
        if not title_elem:
            return None
        
        title = title_elem.get_text(strip=True)
        url = title_elem.get('href', '')
        if not url.startswith('http'):
            url = self.base_url + url
        
        company = None
        for sel in ['a[href*="/empresa/"]', 'p.fs16 a', '[class*="company"]', '[class*="empresa"]']:
            elem = card.select_one(sel)
            if elem:
                company = elem.get_text(strip=True)
                break
        
        salary = None
        for elem in card.select('span, p, div'):
            text = elem.get_text()
            if '$' in text or 'salario' in text.lower():
                salary = text.strip()
                break
        
        location = None
        for sel in ['span[class*="location"]', 'span[class*="ciudad"]', 'p[class*="city"]']:
            elem = card.select_one(sel)
            if elem:
                location = elem.get_text(strip=True)
                break
        
        return ScrapedJob(
            url=url,
            title=title,
            company=company,
            location=location or "Colombia",
            description=None,
            salary_raw=salary,
            source=self.source_name,
        )


class MagnetoScraper(BaseScraper):
    source_name = "magneto"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        all_jobs = []
        for role in roles[:3]:
            jobs = await self._search_single(role)
            all_jobs.extend(jobs)
            await asyncio.sleep(random.uniform(2, 3))
        
        seen = set()
        unique = [j for j in all_jobs if j.url not in seen and not seen.add(j.url)]
        
        if settings.fetch_descriptions:
            for job in unique[:5]:
                desc = await self._fetch_description(job.url)
                if desc:
                    job.description = desc
                await asyncio.sleep(1)
        
        return unique[:self.max_jobs]
    
    async def _search_single(self, role: str) -> List[ScrapedJob]:
        jobs = []
        search_url = f"https://www.magneto365.com/co/empleos?search={role}"
        
        try:
            print(f"   🔍 Magneto: {role}")
            if not await self._safe_goto(search_url, "networkidle"):
                return jobs
            
            await self._scroll_page(3)
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            selectors = [
                'div[class*="JobCard"]',
                'article[class*="job"]',
                'a[href*="/co/empleos/"]',
                'div[class*="card"][class*="job"]',
            ]
            
            cards = []
            for sel in selectors:
                cards = soup.select(sel)
                if cards:
                    break
            
            for card in cards[:self.max_jobs]:
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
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
        salary_elem = card.select_one('[class*="salary"], [class*="salario"]')
        
        return ScrapedJob(
            url=link,
            title=title_elem.get_text(strip=True),
            company=company_elem.get_text(strip=True) if company_elem else None,
            location=location_elem.get_text(strip=True) if location_elem else None,
            description=None,
            salary_raw=salary_elem.get_text(strip=True) if salary_elem else None,
            source=self.source_name,
        )


class ElEmpleoScraper(BaseScraper):
    """Scraper para elempleo.com - uno de los portales más grandes de Colombia."""
    source_name = "elempleo"
    base_url = "https://www.elempleo.com"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        all_jobs = []
        
        for role in roles[:3]:
            jobs = await self._search_single(role)
            all_jobs.extend(jobs)
            await asyncio.sleep(random.uniform(2, 4))
        
        seen = set()
        unique = [j for j in all_jobs if j.url not in seen and not seen.add(j.url)]
        
        if settings.fetch_descriptions:
            for job in unique[:5]:
                desc = await self._fetch_description(job.url)
                if desc:
                    job.description = desc
                await asyncio.sleep(1)
        
        return unique[:self.max_jobs]
    
    async def _search_single(self, role: str) -> List[ScrapedJob]:
        jobs = []
        role_encoded = role.replace(" ", "+")
        search_url = f"{self.base_url}/sitio/listado-ofertas-702175088/-/{role_encoded}/colombia"
        
        try:
            print(f"   🔍 ElEmpleo: {role}")
            if not await self._safe_goto(search_url):
                # Fallback URL
                search_url = f"{self.base_url}/sitio/listado-ofertas-702175088/-/{role_encoded}"
                if not await self._safe_goto(search_url):
                    return jobs
            
            await self._scroll_page(3)
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            selectors = [
                'div.result-item',
                'div[class*="job-card"]',
                'a[href*="/empleo/"]',
                'div[class*="oferta"]',
                'article',
            ]
            
            cards = []
            for sel in selectors:
                cards = soup.select(sel)
                if len(cards) >= 2:
                    break
            
            for card in cards[:self.max_jobs]:
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
        return jobs
    
    def _parse_card(self, card) -> Optional[ScrapedJob]:
        title_elem = (
            card.select_one('a[class*="title"]') or
            card.select_one('h2 a') or card.select_one('h3 a') or
            card.select_one('a[href*="/empleo/"]')
        )
        if not title_elem:
            return None
        
        title = title_elem.get_text(strip=True)
        if len(title) < 3:
            return None
        
        url = title_elem.get('href', '')
        if not url.startswith('http'):
            url = self.base_url + url
        
        company = None
        for sel in ['[class*="company"]', '[class*="empresa"]', 'span.company-name']:
            elem = card.select_one(sel)
            if elem:
                company = elem.get_text(strip=True)
                break
        
        salary = None
        for elem in card.select('span, div, p'):
            text = elem.get_text()
            if '$' in text or 'salario' in text.lower():
                salary = text.strip()
                break
        
        location = None
        for sel in ['[class*="location"]', '[class*="ciudad"]', '[class*="city"]']:
            elem = card.select_one(sel)
            if elem:
                location = elem.get_text(strip=True)
                break
        
        return ScrapedJob(
            url=url,
            title=title,
            company=company,
            location=location or "Colombia",
            description=None,
            salary_raw=salary,
            source=self.source_name,
        )


class ISAScraper(BaseScraper):
    source_name = "isa"
    base_url = "https://www.magneto365.com/co/empresas/isa/empleos"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"   🔍 ISA (Magneto)")
            if not await self._safe_goto(self.base_url, "networkidle"):
                return jobs
            
            await self._scroll_page(2)
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('div[class*="JobCard"], article, a[href*="/empleos/"]'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            if settings.fetch_descriptions:
                for job in jobs[:3]:
                    desc = await self._fetch_description(job.url)
                    if desc:
                        job.description = desc
                    await asyncio.sleep(1)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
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
            source=self.source_name,
        )


class GrupoArgosScraper(BaseScraper):
    source_name = "grupo_argos"
    base_url = "https://jobs.grupoargos.com/Argos/search/?q=&locationsearch="
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"   🔍 Grupo Argos")
            if not await self._safe_goto(self.base_url):
                return jobs
            
            await asyncio.sleep(2)
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('tr.data-row, div.job-item, li.job-listing'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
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
            source=self.source_name,
        )


class HatchScraper(BaseScraper):
    source_name = "hatch"
    base_url = "https://hbcp.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/es/sites/CX_1/jobs?mode=location"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"   🔍 Hatch")
            if not await self._safe_goto(self.base_url, "networkidle"):
                return jobs
            
            # Oracle tarda más
            await asyncio.sleep(5)
            await self._scroll_page(2)
            
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            selectors = [
                'div[class*="job-card"]',
                'li[class*="job"]',
                'div[class*="requisition"]',
                'a[class*="job"]',
            ]
            
            cards = []
            for sel in selectors:
                cards = soup.select(sel)
                if cards:
                    break
            
            for card in cards[:self.max_jobs]:
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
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
            source=self.source_name,
        )


class SiemensScraper(BaseScraper):
    source_name = "siemens"
    base_url = "https://jobs.siemens.com/en_US/externaljobs/SearchJobs/?42386=%5B812059%5D&42386_format=17546&listFilterMode=1"
    
    async def search(self, roles: List[str], cities: List[str]) -> List[ScrapedJob]:
        jobs = []
        try:
            print(f"   🔍 Siemens Colombia")
            if not await self._safe_goto(self.base_url):
                return jobs
            
            await asyncio.sleep(3)
            content = await self.page.content()
            soup = BeautifulSoup(content, 'html.parser')
            
            for card in soup.select('li.job-tile, div.job-item, article.job'):
                job = self._parse_card(card)
                if job:
                    jobs.append(job)
            
            print(f"      ✅ {len(jobs)} ofertas")
        except Exception as e:
            print(f"      ❌ Error: {str(e)[:80]}")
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
            source=self.source_name,
        )


def get_scrapers() -> List[BaseScraper]:
    """Retorna todos los scrapers activos."""
    return [
        LinkedInScraper(),
        ComputrabajoScraper(),
        ElEmpleoScraper(),
        MagnetoScraper(),
        ISAScraper(),
        GrupoArgosScraper(),
        HatchScraper(),
        SiemensScraper(),
    ]
