import asyncio
from datetime import datetime
from typing import List, Optional, Callable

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
    
    async def run_full_search(self, notify_callback: Optional[Callable] = None) -> dict:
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
                print("⚠ No hay perfiles activos")
                return stats
            
            print(f"\n{'='*60}")
            print(f"🚀 Procesando {len(profiles)} perfiles...")
            print(f"{'='*60}")
            
            # Scraping
            all_scraped_jobs = await self._scrape_all_sources(profiles)
            stats["jobs_scraped"] = len(all_scraped_jobs)
            
            # Guardar nuevas
            new_jobs = await self._save_new_jobs(session, all_scraped_jobs)
            stats["jobs_new"] = len(new_jobs)
            
            print(f"\n📊 Scraping: {stats['jobs_scraped']} totales, {stats['jobs_new']} nuevas")
            
            # Evaluar por perfil
            for profile in profiles:
                stats["profiles_processed"] += 1
                print(f"\n{'─'*40}")
                print(f"👤 Evaluando para: {profile.name}")
                print(f"   Roles: {', '.join(profile.roles or [])}")
                print(f"{'─'*40}")
                
                try:
                    matches = await self._evaluate_for_profile(session, profile, new_jobs)
                    stats["evaluations"] += len(matches)
                    
                    # Notificar matches buenos
                    notified_count = 0
                    for match in sorted(matches, key=lambda m: m.score or 0, reverse=True):
                        if match.score and match.score >= settings.min_score_to_notify:
                            if notify_callback:
                                job = await session.get(Job, match.job_id)
                                try:
                                    await notify_callback(profile, match, job)
                                    match.notified = True
                                    match.notified_at = datetime.utcnow()
                                    notified_count += 1
                                    stats["notifications_sent"] += 1
                                except Exception as e:
                                    stats["errors"].append(f"Notify error: {str(e)[:60]}")
                    
                    await session.commit()
                    
                    if notified_count:
                        print(f"   📨 {notified_count} notificaciones enviadas")
                    
                except Exception as e:
                    stats["errors"].append(f"{profile.name}: {str(e)[:80]}")
                    print(f"   ❌ Error: {e}")
        
        print(f"\n{'='*60}")
        print(f"✅ Búsqueda completada")
        print(f"   Ofertas: {stats['jobs_scraped']} | Nuevas: {stats['jobs_new']}")
        print(f"   Evaluaciones: {stats['evaluations']} | Notificadas: {stats['notifications_sent']}")
        if stats['errors']:
            print(f"   ⚠ Errores: {len(stats['errors'])}")
        print(f"{'='*60}\n")
        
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
        
        roles_list = list(all_roles)[:6]
        cities_list = list(all_cities)[:3]
        
        print(f"\n🔍 Buscando roles: {', '.join(roles_list)}")
        print(f"📍 En ciudades: {', '.join(cities_list)}\n")
        
        all_jobs = []
        scrapers = get_scrapers()
        
        for scraper_class in scrapers:
            try:
                async with scraper_class as scraper:
                    jobs = await scraper.search(
                        roles=roles_list,
                        cities=cities_list,
                    )
                    all_jobs.extend(jobs)
                    
                    with_desc = sum(1 for j in jobs if j.description)
                    print(f"   📋 {scraper.source_name}: {len(jobs)} ofertas ({with_desc} con descripción)")
                    
            except Exception as e:
                print(f"   ❌ {scraper_class.source_name}: {str(e)[:80]}")
        
        return all_jobs
    
    async def _save_new_jobs(self, session: AsyncSession, scraped_jobs: List[ScrapedJob]) -> List[Job]:
        new_jobs = []
        
        for scraped in scraped_jobs:
            if not scraped.url or not scraped.title:
                continue
            
            result = await session.execute(
                select(Job).where(Job.url_hash == scraped.url_hash)
            )
            existing = result.scalar_one_or_none()
            
            if existing:
                # Actualizar descripción si no tenía
                if not existing.description and scraped.description:
                    existing.description = scraped.description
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
                scraped_at=datetime.utcnow(),
            )
            
            if scraped.salary_raw:
                min_sal, max_sal = self._parse_salary(scraped.salary_raw)
                job.salary_min = min_sal
                job.salary_max = max_sal
            
            if scraped.posted_text:
                job.posted_date = BaseScraper_parse_date(scraped.posted_text)
            
            session.add(job)
            new_jobs.append(job)
        
        if new_jobs:
            await session.commit()
            for job in new_jobs:
                await session.refresh(job)
        
        return new_jobs
    
    def _parse_salary(self, salary_raw: str) -> tuple:
        import re
        text = salary_raw.lower().replace(".", "").replace(",", "")
        numbers = re.findall(r'(\d+)', text)
        
        if not numbers:
            return None, None
        
        numbers = [int(n) for n in numbers]
        # Si es un número pequeño, probablemente son millones
        numbers = [n * 1000000 if n < 100 else n for n in numbers]
        
        if len(numbers) >= 2:
            return min(numbers), max(numbers)
        elif len(numbers) == 1:
            return numbers[0], numbers[0]
        
        return None, None
    
    async def _evaluate_for_profile(self, session: AsyncSession, profile: Profile, jobs: List[Job]) -> List[Match]:
        matches = []
        filtered = 0
        
        for job in jobs:
            # Verificar si ya fue evaluada
            result = await session.execute(
                select(Match).where(
                    Match.profile_id == profile.id,
                    Match.job_id == job.id
                )
            )
            existing = result.scalar_one_or_none()
            if existing:
                continue
            
            # Filtro rápido sin IA
            if not await evaluator.quick_filter(profile, job):
                filtered += 1
                continue
            
            print(f"   🤖 Evaluando: {job.title[:50]} @ {job.company or 'N/A'}")
            analysis = await evaluator.evaluate(profile, job)
            
            match = Match(
                profile_id=profile.id,
                job_id=job.id,
                score=analysis.get("score", 5.0),
                ai_analysis=analysis,
                evaluated_at=datetime.utcnow(),
            )
            
            session.add(match)
            matches.append(match)
            
            # Rate limit para DeepSeek API
            await asyncio.sleep(0.3)
        
        if matches:
            await session.commit()
        
        if filtered:
            print(f"   🚫 {filtered} ofertas filtradas (no relevantes)")
        print(f"   ✅ {len(matches)} nuevas evaluaciones para {profile.name}")
        return matches


def BaseScraper_parse_date(text: str):
    """Parseo de fecha relativa fuera del contexto de BaseScraper."""
    from datetime import datetime, timedelta
    import re
    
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
