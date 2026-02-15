import asyncio
from datetime import datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Database, Profile, Job, Match
from app.scrapers.sources import get_scrapers, ScrapedJob
from app.ai.evaluator import evaluator
from app.config import settings


class JobMatcherService:
    """Orquesta búsqueda, evaluación y notificación."""
    
    def __init__(self, db: Database):
        self.db = db
    
    async def run_full_search(self, notify_callback=None) -> dict:
        stats = {
            "profiles_processed": 0,
            "jobs_scraped": 0,
            "jobs_new": 0,
            "evaluations": 0,
            "notifications_sent": 0,
            "errors": []
        }
        
        async with self.db.async_session() as session:
            result = await session.execute(
                select(Profile).where(
                    Profile.active == True,
                    Profile.notifications_paused == False
                )
            )
            profiles = result.scalars().all()
            
            if not profiles:
                print("No hay perfiles activos")
                return stats
            
            print(f"Procesando {len(profiles)} perfiles...")
            
            # Scraping
            all_scraped_jobs = await self._scrape_all_sources(profiles)
            stats["jobs_scraped"] = len(all_scraped_jobs)
            
            # Guardar nuevas
            new_jobs = await self._save_new_jobs(session, all_scraped_jobs)
            stats["jobs_new"] = len(new_jobs)
            
            # Evaluar por perfil
            for profile in profiles:
                stats["profiles_processed"] += 1
                print(f"\nEvaluando ofertas para: {profile.name}")
                
                try:
                    matches = await self._evaluate_for_profile(session, profile, new_jobs)
                    stats["evaluations"] += len(matches)
                    
                    for match in matches:
                        if match.score >= settings.min_score_to_notify:
                            if notify_callback:
                                job = await session.get(Job, match.job_id)
                                try:
                                    await notify_callback(profile, match, job)
                                    match.notified = True
                                    match.notified_at = datetime.utcnow()
                                    stats["notifications_sent"] += 1
                                except Exception as e:
                                    stats["errors"].append(f"Notify: {e}")
                    
                    await session.commit()
                    
                except Exception as e:
                    stats["errors"].append(f"{profile.name}: {e}")
                    print(f"Error: {e}")
        
        return stats
    
    async def _scrape_all_sources(self, profiles: List[Profile]) -> List[ScrapedJob]:
        all_roles = set()
        all_cities = set()
        
        for profile in profiles:
            all_roles.update(profile.roles or [])
            all_cities.update(profile.cities or [])
        
        if not all_roles:
            all_roles = {"analista de datos"}
        if not all_cities:
            all_cities = {"Medellín"}
        
        print(f"Buscando roles: {list(all_roles)[:3]}")
        print(f"En ciudades: {list(all_cities)[:2]}")
        
        all_jobs = []
        scrapers = get_scrapers()
        
        for scraper_class in scrapers:
            try:
                async with scraper_class as scraper:
                    jobs = await scraper.search(
                        roles=list(all_roles),
                        cities=list(all_cities)
                    )
                    all_jobs.extend(jobs)
                    print(f"{scraper.source_name}: {len(jobs)} ofertas")
            except Exception as e:
                print(f"Error en {scraper_class.source_name}: {e}")
        
        return all_jobs
    
    async def _save_new_jobs(self, session: AsyncSession, scraped_jobs: List[ScrapedJob]) -> List[Job]:
        new_jobs = []
        
        for scraped in scraped_jobs:
            result = await session.execute(
                select(Job).where(Job.url_hash == scraped.url_hash)
            )
            existing = result.scalar_one_or_none()
            
            if existing:
                continue
            
            job = Job(
                url=scraped.url,
                url_hash=scraped.url_hash,
                title=scraped.title,
                company=scraped.company,
                description=scraped.description,
                location=scraped.location,
                salary_raw=scraped.salary_raw,
                source=scraped.source,
                scraped_at=datetime.utcnow()
            )
            
            if scraped.salary_raw:
                min_sal, max_sal = self._parse_salary(scraped.salary_raw)
                job.salary_min = min_sal
                job.salary_max = max_sal
            
            session.add(job)
            new_jobs.append(job)
        
        if new_jobs:
            await session.commit()
            for job in new_jobs:
                await session.refresh(job)
        
        print(f"Guardadas {len(new_jobs)} ofertas nuevas")
        return new_jobs
    
    def _parse_salary(self, salary_raw: str) -> tuple:
        import re
        text = salary_raw.lower().replace(".", "").replace(",", "")
        numbers = re.findall(r'(\d+)', text)
        
        if not numbers:
            return None, None
        
        numbers = [int(n) for n in numbers]
        numbers = [n * 1000000 if n < 100 else n for n in numbers]
        
        if len(numbers) >= 2:
            return min(numbers), max(numbers)
        elif len(numbers) == 1:
            return numbers[0], numbers[0]
        
        return None, None
    
    async def _evaluate_for_profile(self, session: AsyncSession, profile: Profile, jobs: List[Job]) -> List[Match]:
        matches = []
        
        for job in jobs:
            result = await session.execute(
                select(Match).where(
                    Match.profile_id == profile.id,
                    Match.job_id == job.id
                )
            )
            existing = result.scalar_one_or_none()
            
            if existing:
                continue
            
            if not await evaluator.quick_filter(profile, job):
                continue
            
            print(f"  Evaluando: {job.title} @ {job.company}")
            analysis = await evaluator.evaluate(profile, job)
            
            match = Match(
                profile_id=profile.id,
                job_id=job.id,
                score=analysis.get("score", 5.0),
                ai_analysis=analysis,
                evaluated_at=datetime.utcnow()
            )
            
            session.add(match)
            matches.append(match)
            
            await asyncio.sleep(0.5)
        
        if matches:
            await session.commit()
        
        print(f"  {len(matches)} nuevas evaluaciones para {profile.name}")
        return matches
