import pdfplumber
from pathlib import Path
import re
import json
from typing import Optional
from openai import AsyncOpenAI

from app.config import settings


async def extract_text_from_pdf(pdf_path: str) -> str:
    """Extrae texto de un PDF."""
    text = ""
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
    return text.strip()


async def extract_skills_with_ai(cv_text: str) -> dict:
    """Usa DeepSeek para extraer skills del CV."""
    client = AsyncOpenAI(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
    )
    
    prompt = f"""Analiza este CV y extrae información estructurada.

CV:
{cv_text[:5000]}

Responde SOLO con JSON válido (sin markdown ni backticks):
{{"skills": ["skill1", "skill2"], "years_experience": 3, "suggested_roles": ["rol1", "rol2"], "summary": "Resumen breve del perfil"}}
"""
    
    try:
        response = await client.chat.completions.create(
            model=settings.deepseek_model,
            messages=[
                {"role": "system", "content": "Eres un analizador de CVs. Responde SOLO con JSON válido."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=500,
        )
        
        content = response.choices[0].message.content.strip()
        
        # Limpiar markdown
        content = re.sub(r'^```(?:json)?\s*', '', content)
        content = re.sub(r'\s*```$', '', content)
        
        json_match = re.search(r'\{[\s\S]*\}', content)
        if json_match:
            return json.loads(json_match.group())
        
        return {"skills": [], "years_experience": None, "suggested_roles": []}
    
    except Exception as e:
        print(f"Error extrayendo skills con DeepSeek: {e}")
        return {"skills": [], "years_experience": None, "suggested_roles": []}


async def process_cv(pdf_path: str) -> dict:
    """Procesa un CV completo."""
    cv_text = await extract_text_from_pdf(pdf_path)
    analysis = await extract_skills_with_ai(cv_text)
    
    return {
        "cv_text": cv_text,
        "skills": analysis.get("skills", []),
        "years_experience": analysis.get("years_experience"),
        "suggested_roles": analysis.get("suggested_roles", []),
        "summary": analysis.get("summary", ""),
    }


def save_cv_file(file_bytes: bytes, profile_name: str) -> str:
    """Guarda el archivo PDF del CV."""
    safe_name = re.sub(r'[^a-zA-Z0-9_]', '_', profile_name.lower())
    filename = f"{safe_name}_cv.pdf"
    cv_path = Path(settings.cvs_dir) / filename
    
    with open(cv_path, "wb") as f:
        f.write(file_bytes)
    
    return str(cv_path)
