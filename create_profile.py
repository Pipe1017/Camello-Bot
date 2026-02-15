import asyncio
from app.database import Database, Profile
from app.config import settings

async def create():
    db = Database(settings.database_url)
    await db.init_db()
    
    async with db.async_session() as session:
        profile = Profile(
            name="Felipe Ruiz - Ingeniero Mecánico & Data",
            telegram_chat_id=8569833562,
            cv_text="""
            PERFIL PROFESIONAL
            Ingeniero Mecánico con experiencia en consultoría de ingeniería (HATCH), 
            gestión de proyectos industriales y transición hacia ciencia de datos.
            
            EXPERIENCIA LABORAL
            - HATCH (Consultoría de Ingeniería): Ingeniero de Proyectos
              * Gestión de proyectos mineros y energéticos
              * Coordinación BIM y modelado 3D
              * Análisis de datos de proyectos con Python y Power BI
            
            HABILIDADES TÉCNICAS
            - Python, SQL, Power BI, Tableau
            - AutoCAD, Revit, Navisworks (BIM)
            - Machine Learning, análisis predictivo
            - Gestión de proyectos (PMI)
            """,
            roles=[
                "Ingeniero de datos",
                "Analista de datos", 
                "Data Scientist",
                "Ingeniero de proyectos",
                "BIM Manager",
                "BIM Coordinator",
                "Ingeniero mecánico",
                "Project Engineer"
            ],
            cities=["Medellín", "Bogotá", "Remoto"],
            min_salary=7000000,
            skills=[
                "Python", "SQL", "Power BI", "Tableau",
                "Machine Learning", "AutoCAD", "Revit", "BIM",
                "Gestión de proyectos", "SAP", "Excel avanzado"
            ],
            years_experience=4,
            active=True,
        )
        
        session.add(profile)
        await session.commit()
        print("✅ Perfil creado: Felipe Ruiz - Ingeniero Mecánico & Data")

asyncio.run(create())
