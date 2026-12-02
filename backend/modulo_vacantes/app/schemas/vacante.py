# ==============================================================
# modulo_vacantes / app/schemas/vacante.py
# Esquemas Pydantic — validación de entrada/salida
# ==============================================================

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from app.schemas.tipos import FechaUTC

EstadoVacante = Literal["borrador", "publicada", "en_proceso", "cerrada", "cancelada_desierta"]

# Escala única de dominio del idioma (equivalencias MCER: A1–A2 / B1 / B2–C1 / C2).
NIVELES_IDIOMA = ("Básico", "Intermedio", "Avanzado", "Experto")
NIVELES_EDUCATIVOS = ("Secundarios", "Técnico", "Tecnólogo", "Universitario", "Postgrado")

# Escala anterior, por habilidad. Solo para poder LEER vacantes creadas antes
# del cambio: se traducen al vuelo y al guardar quedan ya con la escala nueva.
NIVEL_IDIOMA_ANTERIOR = {"Regular": "Básico", "Bien": "Intermedio", "Muy bien": "Avanzado"}


class CriteriosEvaluacion(BaseModel):
    """
    Criterios de evaluación automática — SOLO INFORMATIVOS.
    Nunca deben usarse para bloquear el envío de una solicitud; el módulo
    Candidatos los usa únicamente para calcular una etiqueta orientativa.

    Todos los criterios son MÍNIMOS: superarlos también cumple. `idioma_habilidad`
    (habla/lee/escribe) desapareció con la escala nueva; si un cliente antiguo la
    envía, Pydantic la ignora y no rompe nada.
    """
    nivel_educativo_min: str = ""
    graduado_requerido: bool = True
    profesion_keyword: str = ""  # anterior a "titulos_aceptados"; se sigue leyendo en vacantes viejas
    # Títulos que pide la vacante, como los redacta Gestión Humana ("logística",
    # "mecánica automotriz"…). Con acepta_afines, también cumple cualquier título
    # de los núcleos NBC (Ministerio de Educación) listados en nbc_afines.
    titulos_aceptados: list[str] = Field(default_factory=list)
    acepta_afines: bool = False
    nbc_afines: list[str] = Field(default_factory=list)
    experiencia_min_anios: Optional[float] = None
    idioma_requerido: str = ""
    idioma_nivel_min: str = NIVELES_IDIOMA[0]  # Básico | Intermedio | Avanzado | Experto
    certificaciones_keywords: list[str] = Field(default_factory=list)

    @field_validator("idioma_nivel_min")
    @classmethod
    def normalizar_nivel_idioma(cls, v: str) -> str:
        v = (v or "").strip()
        v = NIVEL_IDIOMA_ANTERIOR.get(v, v)
        return v if v in NIVELES_IDIOMA else NIVELES_IDIOMA[0]

    @field_validator("titulos_aceptados")
    @classmethod
    def maximo_10_titulos(cls, v: list[str]) -> list[str]:
        limpios = [t.strip() for t in v if t and t.strip()]
        if len(limpios) > 10:
            raise ValueError("No se pueden pedir más de 10 títulos.")
        return limpios

    @field_validator("nbc_afines")
    @classmethod
    def codigos_nbc(cls, v: list[str]) -> list[str]:
        codigos = list(dict.fromkeys(str(c).strip() for c in v if str(c).strip()))
        if any(not c.isdigit() for c in codigos):
            raise ValueError("Los núcleos afines deben ser códigos NBC numéricos.")
        return codigos

    @field_validator("certificaciones_keywords")
    @classmethod
    def maximo_5_certificaciones(cls, v: list[str]) -> list[str]:
        limpias = [c.strip() for c in v if c and c.strip()]
        if len(limpias) > 5:
            raise ValueError("No se pueden pedir más de 5 certificaciones.")
        return limpias


class VacanteBase(BaseModel):
    proceso_no: str = Field(min_length=1, max_length=50)
    cargo: str = Field(min_length=1, max_length=200)
    descripcion: Optional[str] = None
    area: Optional[str] = None
    salario: Optional[str] = None
    tipo_vinculacion: Optional[str] = None
    sede: Optional[str] = None
    plazas: int = 1
    fecha_apertura: Optional[date] = None
    fecha_cierre: Optional[date] = None
    hora_cierre: str = "16:00"
    publico_objetivo: str = "Externo"
    conocimientos_complementarios: Optional[str] = None
    requisitos_obligatorios: Optional[str] = None
    estado: EstadoVacante = "publicada"
    criterios: CriteriosEvaluacion = Field(default_factory=CriteriosEvaluacion)


# Palabras que solo dicen el TIPO de carrera, no cuál. Un título aceptado hecho
# solo de estas ("Ingeniería", "Tecnología en", "Profesional") aceptaría
# cualquier carrera de ese tipo: un ingeniero ambiental para un cargo de sistemas.
PALABRAS_TITULO_GENERICAS = {
    "ingenieria", "ingeniero", "ingeniera", "tecnologia", "tecnologo", "tecnologa", "tecnico", "tecnica",
    "profesional", "licenciatura", "licenciado", "licenciada", "pregrado", "posgrado", "postgrado",
    "especializacion", "especialista", "maestria", "magister", "doctorado", "carrera", "titulo", "estudios",
    "universitario", "universitaria", "afines", "afin",
}
_PALABRAS_DE_ENLACE = {"de", "del", "la", "las", "el", "los", "en", "y", "e", "o", "u", "para", "con", "a", "al"}


def titulo_es_generico(titulo: str) -> bool:
    """True si el título no nombra ninguna rama: "Ingeniería", "Tecnología en", "Profesional"."""
    import re
    import unicodedata

    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", titulo or "") if unicodedata.category(c) != "Mn").lower()
    palabras = [p for p in re.split(r"[^a-z0-9]+", sin_tildes) if p and p not in _PALABRAS_DE_ENLACE]
    return all(p in PALABRAS_TITULO_GENERICAS for p in palabras)


class _VacanteConRequisitosObligatorios(VacanteBase):
    """
    Toda vacante exige estudios (nivel educativo y títulos aceptados) y
    experiencia; solo los conocimientos complementarios (idioma y
    certificaciones) son opcionales.
    Se valida al crear o editar — no en VacanteOut, para que las vacantes
    guardadas antes de esta regla se sigan pudiendo leer.
    """

    @model_validator(mode="after")
    def exigir_estudios_y_experiencia(self):
        c = self.criterios
        if c.nivel_educativo_min not in NIVELES_EDUCATIVOS:
            raise ValueError("Indica el nivel educativo mínimo de la vacante.")
        if not c.titulos_aceptados:
            raise ValueError("Indica al menos un título aceptado (la profesión que pide la convocatoria).")
        genericos = [t for t in c.titulos_aceptados if titulo_es_generico(t)]
        if genericos:
            raise ValueError(
                f'"{genericos[0]}" es muy general y aceptaría cualquier carrera de ese tipo: '
                'escribe la rama, por ejemplo "Ingeniería de sistemas".'
            )
        if c.experiencia_min_anios is None or c.experiencia_min_anios < 0:
            raise ValueError("Indica los años mínimos de experiencia (0 si el cargo no exige experiencia).")
        return self


class VacanteCrear(_VacanteConRequisitosObligatorios):
    pass


class VacanteActualizar(_VacanteConRequisitosObligatorios):
    pass


class CambiarEstadoVacante(BaseModel):
    estado: EstadoVacante


class VacanteOut(VacanteBase):
    id: str
    esta_cerrada: bool = False
    aun_no_abre: bool = False
    tiene_documento_pdf: bool = False
    creada_por_nombre: Optional[str] = None
    fecha_creacion: Optional[FechaUTC] = None

    model_config = {"from_attributes": True}


class EstadisticasVacantes(BaseModel):
    total: int
    activas: int
    ocultas: int
    abiertas: int
    cerradas: int
    por_estado: dict[str, int]
    recientes: list[VacanteOut]


class EventoAuditoriaOut(BaseModel):
    id: str
    tipo: str
    descripcion: str
    actor_nombre: Optional[str] = None
    actor_rol: Optional[str] = None
    entidad_tipo: Optional[str] = None
    entidad_id: Optional[str] = None
    fecha: Optional[FechaUTC] = None

    model_config = {"from_attributes": True}
