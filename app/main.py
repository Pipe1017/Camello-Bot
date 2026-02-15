import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.database import Database
from app.bot.telegram import TelegramBot
from app.services.job_matcher import JobMatcherService


db = Database(settings.database_url)
bot: TelegramBot = None
scheduler: AsyncIOScheduler = None
matcher: JobMatcherService = None


async def scheduled_search():
    print(f"\n🔍 Búsqueda programada...")
    try:
        stats = await matcher.run_full_search(notify_callback=bot.send_job_notification)
        print(f"✅ Completada: {stats}")
    except Exception as e:
        print(f"❌ Error en búsqueda programada: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot, scheduler, matcher
    
    print("🚀 Iniciando Job Hunter v2...")
    print(f"🤖 IA: DeepSeek ({settings.deepseek_model})")
    
    await db.init_db()
    print("✅ Base de datos inicializada")
    
    matcher = JobMatcherService(db)
    
    bot = TelegramBot(db)
    await bot.start()
    
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        scheduled_search,
        trigger=IntervalTrigger(hours=settings.search_interval_hours),
        id="job_search",
        replace_existing=True,
    )
    scheduler.start()
    print(f"⏰ Scheduler: cada {settings.search_interval_hours} horas")
    
    print(f"\n✅ Job Hunter v2 listo!")
    print(f"📱 Bot: @{(await bot.app.bot.get_me()).username}")
    print(f"🌐 API: http://localhost:8000")
    print(f"📊 Admin: {settings.telegram_admin_chat_id}")
    print(f"🔍 Fuentes: LinkedIn, Computrabajo, ElEmpleo, Magneto, ISA, Argos, Hatch, Siemens\n")
    
    yield
    
    print("\n🛑 Deteniendo...")
    scheduler.shutdown()
    await bot.stop()
    print("👋 Hasta luego!")


app = FastAPI(title="Job Hunter v2", lifespan=lifespan)


@app.get("/")
async def root():
    return {"status": "running", "service": "Job Hunter v2", "ai": "DeepSeek"}


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.post("/search/run")
async def run_search():
    stats = await matcher.run_full_search(notify_callback=bot.send_job_notification)
    return stats


@app.get("/stats")
async def stats():
    from sqlalchemy import select, func
    from app.database import Profile, Job, Match
    
    async with db.async_session() as session:
        profiles = await session.execute(select(func.count(Profile.id)))
        jobs = await session.execute(select(func.count(Job.id)))
        matches = await session.execute(select(func.count(Match.id)))
        
        return {
            "profiles": profiles.scalar(),
            "jobs": jobs.scalar(),
            "matches": matches.scalar(),
        }


def main():
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
