import pdfplumber
from pathlib import Path
import re
import json
from typing import Optional
import ollama as ollama_client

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
    """Usa IA para extraer skills del CV."""
    prompt = f"""Analiza este CV y extrae información estructurada.

CV:
{cv_text[:4000]}

Responde SOLO con JSON:
{{"skills": ["skill1", "skill2"], "years_experience": 3, "suggested_roles": ["rol1", "rol2"], "summary": "Resumen breve"}}
"""
    
    try:
        response = ollama_client.chat(
            model=settings.ollama_model,
            messages=[{"role": "user", "content": prompt}],
            options={"temperature": 0.1}
        )
        
        content = response["message"]["content"]
        json_match = re.search(r'\{[\s\S]*\}', content)
        if json_match:
            return json.loads(json_match.group())
        
        return {"skills": [], "years_experience": None, "suggested_roles": []}
    
    except Exception as e:
        print(f"Error extrayendo skills: {e}")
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
