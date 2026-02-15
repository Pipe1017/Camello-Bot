import json
import re
from typing import Optional
import ollama as ollama_client

from app.config import settings
from app.database import Profile, Job


class JobEvaluator:
    """Evalúa ofertas de trabajo contra perfiles usando IA local."""
    
    def __init__(self):
        self.model = settings.ollama_model
    
    def _build_prompt(self, profile: Profile, job: Job) -> str:
        prompt = f"""Eres un reclutador profesional evaluando si una oferta de trabajo es adecuada para un candidato.

=== PERFIL DEL CANDIDATO ===
Nombre: {profile.name}
Años de experiencia: {profile.years_experience or 'No especificado'}
Habilidades: {', '.join(profile.skills) if profile.skills else 'No especificadas'}
Roles que busca: {', '.join(profile.roles) if profile.roles else 'No especificados'}
Ubicaciones preferidas: {', '.join(profile.cities) if profile.cities else 'Cualquiera'}
Salario mínimo aceptable: ${profile.min_salary:,} COP mensual

=== OFERTA DE TRABAJO ===
Título del puesto: {job.title}
Empresa: {job.company or 'No especificada'}
Salario ofrecido: {job.salary_raw or 'No especificado'}
Ubicación: {job.location or 'No especificada'}
Descripción: {job.description[:800] if job.description else 'No disponible'}

=== INSTRUCCIONES ===
Evalúa objetivamente comparando el perfil del candidato con los requisitos de la oferta.

Criterios de puntuación:
- 1-3: No hay match (rol completamente diferente, o salario muy por debajo del mínimo)
- 4-5: Match parcial (algunos skills coinciden pero rol o salario no son ideales)
- 6-7: Buen match (rol similar, la mayoría de skills coinciden, salario aceptable)
- 8-9: Excelente match (rol ideal, skills coinciden, salario competitivo)
- 10: Match perfecto

Sé honesto y crítico. Si el salario ofrecido es menor al mínimo del candidato, eso debe bajar el score.

Responde SOLO con JSON válido:
{{"score": <1-10>, "match_skills": ["skill1"], "missing_skills": ["skill1"], "salary_analysis": "<bajo/adecuado/alto vs expectativa>", "role_match": "<qué tan similar es el rol>", "summary": "<resumen de 20 palabras>", "recommendation": "<Aplicar urgente|Aplicar|Considerar|No aplica>"}}
"""
        return prompt
    
    async def evaluate(self, profile: Profile, job: Job) -> dict:
        prompt = self._build_prompt(profile, job)
        
        try:
            response = ollama_client.chat(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.3, "num_predict": 500}
            )
            
            content = response["message"]["content"]
            
            # Limpiar escapes inválidos
            content = content.replace('\\_', '_').replace('\\-', '-')
            content = re.sub(r'\\([^"\\nrtbfu])', r'\1', content)
            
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
            
            print(f"      → No se pudo parsear respuesta")
            return self._default_analysis()
            
        except json.JSONDecodeError as e:
            print(f"      → Error JSON: {str(e)[:50]}")
            return self._default_analysis()
        except Exception as e:
            print(f"      → Error: {str(e)[:50]}")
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
        if job.salary_max and profile.min_salary:
            if job.salary_max < profile.min_salary * 0.5:
                return False
        return True


evaluator = JobEvaluator()
