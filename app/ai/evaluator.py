import json
import re
import asyncio
from typing import Optional
from openai import AsyncOpenAI

from app.config import settings
from app.database import Profile, Job


class JobEvaluator:
    """Evalúa ofertas de trabajo contra perfiles usando DeepSeek API."""
    
    def __init__(self):
        self.client = AsyncOpenAI(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
        )
        self.model = settings.deepseek_model
    
    def _build_prompt(self, profile: Profile, job: Job) -> str:
        description_text = job.description[:1500] if job.description else "No disponible"
        
        prompt = f"""Eres un reclutador profesional evaluando si una oferta de trabajo es adecuada para un candidato.

=== PERFIL DEL CANDIDATO ===
Nombre: {profile.name}
Años de experiencia: {profile.years_experience or 'No especificado'}
Habilidades: {', '.join(profile.skills) if profile.skills else 'No especificadas'}
Roles que busca: {', '.join(profile.roles) if profile.roles else 'No especificados'}
Ubicaciones preferidas: {', '.join(profile.cities) if profile.cities else 'Cualquiera'}
Salario mínimo aceptable: ${profile.min_salary:,} COP mensual

=== OFERTA DE TRABAJO ===
Título: {job.title}
Empresa: {job.company or 'No especificada'}
Salario: {job.salary_raw or 'No especificado'}
Ubicación: {job.location or 'No especificada'}
Fuente: {job.source}
Descripción: {description_text}

=== INSTRUCCIONES ===
Evalúa objetivamente. Criterios:
- 1-3: No hay match (rol diferente, salario muy bajo)
- 4-5: Match parcial (algunos skills coinciden pero rol/salario no ideales)
- 6-7: Buen match (rol similar, mayoría de skills, salario aceptable)
- 8-9: Excelente match (rol ideal, skills coinciden, salario competitivo)
- 10: Match perfecto

Si el salario es menor al mínimo del candidato, baja el score.
Si no hay descripción, evalúa solo por título/empresa/ubicación y sé conservador.

Responde SOLO con JSON válido (sin markdown, sin backticks):
{{"score": <1-10>, "match_skills": ["skill1"], "missing_skills": ["skill1"], "salary_analysis": "<bajo/adecuado/alto/no_especificado>", "role_match": "<descripción breve>", "summary": "<resumen de 20 palabras máximo>", "recommendation": "<Aplicar urgente|Aplicar|Considerar|No aplica>"}}"""
        return prompt
    
    async def evaluate(self, profile: Profile, job: Job) -> dict:
        prompt = self._build_prompt(profile, job)
        
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "Eres un evaluador de ofertas laborales. Responde SOLO con JSON válido, sin markdown ni explicaciones adicionales."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                max_tokens=500,
            )
            
            content = response.choices[0].message.content.strip()
            
            # Limpiar posible markdown
            content = re.sub(r'^```(?:json)?\s*', '', content)
            content = re.sub(r'\s*```$', '', content)
            content = content.strip()
            
            # Extraer JSON
            json_match = re.search(r'\{[^{}]*"score"[^{}]*\}', content, re.DOTALL)
            if not json_match:
                json_match = re.search(r'\{[\s\S]*?\}', content)
            
            if json_match:
                json_str = json_match.group()
                json_str = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', json_str)
                json_str = re.sub(r',\s*}', '}', json_str)
                json_str = re.sub(r',\s*]', ']', json_str)
                
                analysis = json.loads(json_str)
                analysis["score"] = max(1, min(10, float(analysis.get("score", 5))))
                
                print(f"      → Score: {analysis['score']:.0f}/10 | {analysis.get('recommendation', 'N/A')}")
                return analysis
            
            print(f"      → No se pudo parsear respuesta de DeepSeek")
            return self._default_analysis()
            
        except json.JSONDecodeError as e:
            print(f"      → Error JSON: {str(e)[:80]}")
            return self._default_analysis()
        except Exception as e:
            print(f"      → Error DeepSeek API: {str(e)[:80]}")
            return self._default_analysis()
    
    def _default_analysis(self) -> dict:
        return {
            "score": 5.0,
            "match_skills": [],
            "missing_skills": [],
            "salary_analysis": "No evaluado",
            "role_match": "No evaluado",
            "summary": "No se pudo evaluar automáticamente",
            "recommendation": "Revisar manualmente"
        }
    
    async def quick_filter(self, profile: Profile, job: Job) -> bool:
        """Filtro rápido sin IA para descartar ofertas obviamente no relevantes."""
        if job.salary_max and profile.min_salary:
            if job.salary_max < profile.min_salary * 0.5:
                return False
        
        # Filtro por título - descartar si no tiene ninguna palabra clave relevante
        if job.title and profile.roles:
            title_lower = job.title.lower()
            role_keywords = set()
            for role in profile.roles:
                role_keywords.update(role.lower().split())
            
            # Remover palabras comunes
            stopwords = {'de', 'en', 'el', 'la', 'los', 'las', 'y', 'o', 'a', 'the', 'of', 'and', 'or'}
            role_keywords -= stopwords
            
            if role_keywords and not any(kw in title_lower for kw in role_keywords):
                return False
        
        return True


evaluator = JobEvaluator()
