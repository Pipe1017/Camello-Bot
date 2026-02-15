import asyncio
from datetime import datetime
from typing import Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters
)
from sqlalchemy import select

from app.config import settings
from app.database import Database, Profile, Job, Match
from app.services.cv_parser import process_cv, save_cv_file


WAITING_NAME, WAITING_CV, WAITING_ROLES, WAITING_CITIES, WAITING_SALARY = range(5)


class TelegramBot:
    """Bot de Telegram para gestionar perfiles y recibir notificaciones."""
    
    def __init__(self, db: Database):
        self.db = db
        self.app: Optional[Application] = None
    
    async def start(self):
        self.app = Application.builder().token(settings.telegram_bot_token).build()
        
        # Comandos
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("help", self.cmd_help))
        self.app.add_handler(CommandHandler("perfiles", self.cmd_perfiles))
        self.app.add_handler(CommandHandler("buscar_ahora", self.cmd_buscar_ahora))
        self.app.add_handler(CommandHandler("mis_ofertas", self.cmd_mis_ofertas))
        self.app.add_handler(CommandHandler("pausar", self.cmd_pausar))
        self.app.add_handler(CommandHandler("reanudar", self.cmd_reanudar))
        
        conv_handler = ConversationHandler(
            entry_points=[CommandHandler("nuevo_perfil", self.new_profile_start)],
            states={
                WAITING_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.new_profile_name)],
                WAITING_CV: [MessageHandler(filters.Document.PDF, self.new_profile_cv)],
                WAITING_ROLES: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.new_profile_roles)],
                WAITING_CITIES: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.new_profile_cities)],
                WAITING_SALARY: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.new_profile_salary)],
            },
            fallbacks=[CommandHandler("cancelar", self.new_profile_cancel)],
        )
        self.app.add_handler(conv_handler)
        self.app.add_handler(CallbackQueryHandler(self.handle_callback))
        
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling()
        
        print("🤖 Bot de Telegram iniciado")
    
    async def stop(self):
        if self.app:
            await self.app.updater.stop()
            await self.app.stop()
            await self.app.shutdown()
    
    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id
        
        async with self.db.async_session() as session:
            result = await session.execute(
                select(Profile).where(Profile.telegram_chat_id == chat_id)
            )
            profile = result.scalar_one_or_none()
        
        if profile:
            await update.message.reply_text(
                f"¡Hola {profile.name}! 👋\n\n"
                f"Comandos:\n"
                f"/mis_ofertas - Ver ofertas\n"
                f"/buscar_ahora - Buscar ahora\n"
                f"/pausar - Pausar notificaciones"
            )
        else:
            await update.message.reply_text(
                "¡Hola! 👋 Soy Job Hunter.\n\n"
                "Te ayudo a encontrar trabajo.\n"
                "Usa /nuevo_perfil para empezar."
            )
    
    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        text = """📖 Comandos:

/nuevo_perfil - Crear perfil
/mis_ofertas - Ver ofertas pendientes
/buscar_ahora - Forzar búsqueda
/pausar - Pausar notificaciones
/reanudar - Reanudar notificaciones
/perfiles - Ver todos (admin)
"""
        await update.message.reply_text(text)
    
    async def cmd_perfiles(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.id != settings.telegram_admin_chat_id:
            await update.message.reply_text("⛔ Solo admin")
            return
        
        async with self.db.async_session() as session:
            result = await session.execute(select(Profile))
            profiles = result.scalars().all()
        
        if not profiles:
            await update.message.reply_text("No hay perfiles. Usa /nuevo_perfil")
            return
        
        text = "👥 Perfiles:\n\n"
        for p in profiles:
            status = "✅" if p.active else "⏸️"
            text += f"{status} {p.name}\n   Roles: {', '.join(p.roles or [])}\n\n"
        
        await update.message.reply_text(text)
    
    async def cmd_buscar_ahora(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("🔍 Buscando... puede tomar unos minutos.")
        
        from app.services.job_matcher import JobMatcherService
        
        matcher = JobMatcherService(self.db)
        stats = await matcher.run_full_search(notify_callback=self.send_job_notification)
        
        await update.message.reply_text(
            f"✅ Búsqueda completada\n\n"
            f"Ofertas: {stats['jobs_scraped']}\n"
            f"Nuevas: {stats['jobs_new']}\n"
            f"Evaluadas: {stats['evaluations']}\n"
            f"Notificadas: {stats['notifications_sent']}"
        )
    
    async def cmd_mis_ofertas(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id
        
        async with self.db.async_session() as session:
            result = await session.execute(
                select(Profile).where(Profile.telegram_chat_id == chat_id)
            )
            profile = result.scalar_one_or_none()
            
            if not profile:
                await update.message.reply_text("Usa /nuevo_perfil primero.")
                return
            
            result = await session.execute(
                select(Match, Job)
                .join(Job)
                .where(Match.profile_id == profile.id, Match.status == "pending", Match.score >= 5.0)
                .order_by(Match.score.desc())
                .limit(5)
            )
            matches = result.all()
        
        if not matches:
            await update.message.reply_text("No tienes ofertas pendientes 🎉")
            return
        
        await update.message.reply_text(f"📋 {len(matches)} ofertas pendientes:")
        
        for match, job in matches:
            await self._send_job_card(update.effective_chat.id, profile, match, job)
            await asyncio.sleep(0.5)
    
    async def cmd_pausar(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id
        async with self.db.async_session() as session:
            result = await session.execute(
                select(Profile).where(Profile.telegram_chat_id == chat_id)
            )
            profile = result.scalar_one_or_none()
            if profile:
                profile.notifications_paused = True
                await session.commit()
                await update.message.reply_text("⏸️ Pausado. Usa /reanudar para activar.")
    
    async def cmd_reanudar(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id
        async with self.db.async_session() as session:
            result = await session.execute(
                select(Profile).where(Profile.telegram_chat_id == chat_id)
            )
            profile = result.scalar_one_or_none()
            if profile:
                profile.notifications_paused = False
                await session.commit()
                await update.message.reply_text("▶️ Notificaciones activadas.")
    
    # Nuevo perfil
    async def new_profile_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📝 Crear perfil\n\n¿Cuál es tu nombre completo?")
        return WAITING_NAME
    
    async def new_profile_name(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        context.user_data["name"] = update.message.text.strip()
        await update.message.reply_text(f"Hola {context.user_data['name']} 👋\n\nEnvíame tu CV en PDF.")
        return WAITING_CV
    
    async def new_profile_cv(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        document = update.message.document
        await update.message.reply_text("📄 Procesando CV con IA...")
        
        file = await document.get_file()
        file_bytes = await file.download_as_bytearray()
        
        cv_path = save_cv_file(bytes(file_bytes), context.user_data["name"])
        cv_data = await process_cv(cv_path)
        
        context.user_data["cv_path"] = cv_path
        context.user_data["cv_text"] = cv_data["cv_text"]
        context.user_data["skills"] = cv_data["skills"]
        
        skills_text = ", ".join(cv_data["skills"][:10]) or "No detectados"
        suggested = ", ".join(cv_data.get("suggested_roles", [])[:5])
        
        text = f"✅ CV procesado\n\nSkills: {skills_text}\n"
        if suggested:
            text += f"Roles sugeridos: {suggested}\n"
        text += f"\n¿Qué roles buscas? (separados por coma)\nEj: analista de datos, ingeniero de datos"
        
        await update.message.reply_text(text)
        return WAITING_ROLES
    
    async def new_profile_roles(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        roles = [r.strip() for r in update.message.text.split(",")]
        context.user_data["roles"] = roles
        await update.message.reply_text(
            f"Roles: {', '.join(roles)} ✓\n\n"
            f"¿Ciudades? (separados por coma)\n"
            f"Ej: Medellín, Remoto"
        )
        return WAITING_CITIES
    
    async def new_profile_cities(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        cities = [c.strip() for c in update.message.text.split(",")]
        context.user_data["cities"] = cities
        await update.message.reply_text(
            f"Ciudades: {', '.join(cities)} ✓\n\n"
            f"¿Salario mínimo? (número en COP)\n"
            f"Ej: 6000000"
        )
        return WAITING_SALARY
    
    async def new_profile_salary(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            salary = int(update.message.text.replace(".", "").replace(",", "").strip())
        except ValueError:
            await update.message.reply_text("Solo el número. Ej: 6000000")
            return WAITING_SALARY
        
        async with self.db.async_session() as session:
            profile = Profile(
                name=context.user_data["name"],
                telegram_chat_id=update.effective_chat.id,
                cv_path=context.user_data.get("cv_path"),
                cv_text=context.user_data.get("cv_text"),
                roles=context.user_data["roles"],
                cities=context.user_data["cities"],
                min_salary=salary,
                skills=context.user_data.get("skills", []),
                active=True,
            )
            session.add(profile)
            await session.commit()
        
        await update.message.reply_text(
            f"🎉 Perfil creado!\n\n"
            f"Nombre: {context.user_data['name']}\n"
            f"Roles: {', '.join(context.user_data['roles'])}\n"
            f"Salario: ${salary:,} COP\n\n"
            f"Usa /buscar_ahora para empezar."
        )
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def new_profile_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        context.user_data.clear()
        await update.message.reply_text("❌ Cancelado")
        return ConversationHandler.END
    
    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()
        
        data = query.data
        
        if data.startswith("applied_"):
            match_id = int(data.split("_")[1])
            await self._mark_status(match_id, "applied")
            await query.message.reply_text("✅ Marcado como aplicado")
        elif data.startswith("skip_"):
            match_id = int(data.split("_")[1])
            await self._mark_status(match_id, "skipped")
            await query.message.reply_text("⏭️ Descartado")
    
    async def _mark_status(self, match_id: int, status: str):
        async with self.db.async_session() as session:
            match = await session.get(Match, match_id)
            if match:
                match.status = status
                await session.commit()
    
    async def send_job_notification(self, profile: Profile, match: Match, job: Job):
        await self._send_job_card(profile.telegram_chat_id, profile, match, job)
    
    async def _send_job_card(self, chat_id: int, profile: Profile, match: Match, job: Job):
        analysis = match.ai_analysis or {}
        
        emoji = "🔥" if match.score >= 8 else "⭐" if match.score >= 6 else "👀"
        
        text = f"{emoji} Score {match.score:.1f}/10\n\n"
        text += f"*{self._escape_md(job.title)}*\n"
        if job.company:
            text += f"🏢 {self._escape_md(job.company)}\n"
        if job.salary_raw:
            text += f"💰 {self._escape_md(job.salary_raw)}\n"
        if job.location:
            text += f"📍 {self._escape_md(job.location)}\n"
        text += f"📡 {job.source}\n"
        
        summary = analysis.get("summary", "")
        if summary:
            text += f"\n📝 {self._escape_md(summary)}\n"
        
        rec = analysis.get("recommendation", "")
        if rec:
            text += f"\n🎯 {self._escape_md(rec)}"
        
        # Skills que matchean
        match_skills = analysis.get("match_skills", [])
        if match_skills:
            text += f"\n✅ Skills: {', '.join(match_skills[:5])}"
        
        keyboard = [
            [
                InlineKeyboardButton("✅ Aplicado", callback_data=f"applied_{match.id}"),
                InlineKeyboardButton("⏭️ Skip", callback_data=f"skip_{match.id}"),
            ],
            [InlineKeyboardButton("🔗 Ver oferta", url=job.url)]
        ]
        
        try:
            await self.app.bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Exception:
            # Fallback sin Markdown si falla el parsing
            await self.app.bot.send_message(
                chat_id=chat_id,
                text=text.replace('*', ''),
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
    
    @staticmethod
    def _escape_md(text: str) -> str:
        """Escapa caracteres especiales de Markdown."""
        if not text:
            return ""
        for char in ['_', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']:
            text = text.replace(char, f'\\{char}')
        return text
