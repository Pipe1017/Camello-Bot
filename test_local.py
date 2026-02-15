import asyncio
from app.database import Database, Profile, Job
from app.services.job_matcher import JobMatcherService
from app.scrapers.sources import get_scrapers
from app.ai.evaluator import evaluator
from app.config import settings

async def test_scrapers():
    """Probar todos los scrapers"""
    print("=" * 60)
    print("🔍 PROBANDO SCRAPERS")
    print("=" * 60)
    
    scrapers = get_scrapers()
    total = 0
    
    for scraper_class in scrapers:
        try:
            async with scraper_class as scraper:
                jobs = await scraper.search(
                    ["analista de datos", "ingeniero de datos", "ingeniero mecánico"], 
                    ["Medellín", "Colombia"]
                )
                total += len(jobs)
                with_desc = sum(1 for j in jobs if j.description)
                print(f"\n📋 {scraper.source_name.upper()}: {len(jobs)} ofertas ({with_desc} con descripción)")
                for j in jobs[:3]:
                    print(f"   • {j.title}")
                    print(f"     {j.company} | {j.location or 'Sin ubicación'}")
                    if j.salary_raw:
                        print(f"     💰 {j.salary_raw}")
                    if j.description:
                        print(f"     📝 {j.description[:100]}...")
        except Exception as e:
            print(f"\n❌ {scraper_class.source_name}: {e}")
    
    print(f"\n{'='*60}")
    print(f"📊 TOTAL: {total} ofertas de {len(scrapers)} fuentes")

async def test_ai():
    """Probar DeepSeek AI"""
    print("\n" + "=" * 60)
    print("🤖 PROBANDO DEEPSEEK AI")
    print("=" * 60)
    
    profile = Profile(
        id=1, name="Test", telegram_chat_id=123,
        roles=["Data Scientist", "Ingeniero de datos"],
        cities=["Medellín"], min_salary=7000000,
        skills=["Python", "SQL", "Power BI", "BIM"],
        years_experience=4
    )
    
    job = Job(
        id=1, url="http://test.com", url_hash="abc",
        title="Ingeniero de Datos", company="EPM",
        salary_raw="$8.000.000 - $12.000.000",
        location="Medellín", source="test",
        description="Buscamos Ingeniero de Datos con experiencia en Python, SQL, ETL pipelines. "
                    "Conocimientos en AWS o GCP. Experiencia mínima 3 años en sector energético."
    )
    
    print(f"\n📝 Evaluando: {job.title} @ {job.company}")
    print(f"   Con descripción: Sí ({len(job.description)} chars)")
    result = await evaluator.evaluate(profile, job)
    
    print(f"\n📊 RESULTADO:")
    print(f"   Score: {result.get('score', 'N/A')}/10")
    print(f"   Recomendación: {result.get('recommendation', 'N/A')}")
    print(f"   Skills match: {result.get('match_skills', [])}")
    print(f"   Skills faltantes: {result.get('missing_skills', [])}")
    print(f"   Salario: {result.get('salary_analysis', 'N/A')}")
    print(f"   Resumen: {result.get('summary', 'N/A')}")

async def test_full_flow():
    """Flujo completo"""
    print("\n" + "=" * 60)
    print("🚀 FLUJO COMPLETO")
    print("=" * 60)
    
    db = Database(settings.database_url)
    await db.init_db()
    
    matcher = JobMatcherService(db)
    
    async def notify(profile, match, job):
        emoji = "🔥" if match.score >= 8 else "✅" if match.score >= 6 else "⚠️"
        print(f"\n{emoji} Score {match.score:.1f}/10 | {job.title}")
        print(f"   🏢 {job.company} | 📍 {job.location or 'N/A'}")
        print(f"   💰 {job.salary_raw or 'No especificado'}")
        print(f"   🎯 {match.ai_analysis.get('recommendation', 'N/A')}")
    
    stats = await matcher.run_full_search(notify_callback=notify)
    
    print(f"\n📊 ESTADÍSTICAS:")
    print(f"   Ofertas: {stats['jobs_scraped']} | Nuevas: {stats['jobs_new']}")
    print(f"   Evaluaciones: {stats['evaluations']}")
    print(f"   Notificaciones: {stats['notifications_sent']}")

async def main():
    import sys
    test = sys.argv[1] if len(sys.argv) > 1 else "scrapers"
    
    if test in ["scrapers", "all"]:
        await test_scrapers()
    if test in ["ai", "all"]:
        await test_ai()
    if test in ["full", "all"]:
        await test_full_flow()

if __name__ == "__main__":
    asyncio.run(main())
