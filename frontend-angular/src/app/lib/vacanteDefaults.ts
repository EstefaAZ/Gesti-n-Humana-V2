import { NIVELES_IDIOMA, normalizarNivelIdioma } from "../data/catalogos";

// El backend genera el id al crear la vacante, así que un borrador nuevo no lo trae.
export function vacanteVacia() {
  return {
    procesoNo: "",
    cargo: "",
    descripcion: "",
    area: "",
    salario: "",
    tipoVinculacion: "",
    sede: "",
    plazas: 1,
    fechaApertura: "",
    fechaCierre: "",
    horaCierre: "16:00",
    publicoObjetivo: "Externo",
    conocimientosComplementarios: "",
    requisitosObligatorios: "",
    estado: "publicada",
    criterios: {
      nivelEducativoMin: "",
      graduadoRequerido: true,
      profesionKeyword: "",
      titulosAceptados: [""],
      aceptaAfines: true,
      nbcAfines: [],
      experienciaMinAnios: "",
      idiomaRequerido: "",
      idiomaNivelMin: "Básico",
      certificacionesKeywords: [],
    },
  };
}

// Palabras que solo dicen el TIPO de carrera, no cuál (misma lista que el backend).
const PALABRAS_TITULO_GENERICAS = new Set([
  "ingenieria", "ingeniero", "ingeniera", "tecnologia", "tecnologo", "tecnologa", "tecnico", "tecnica",
  "profesional", "licenciatura", "licenciado", "licenciada", "pregrado", "posgrado", "postgrado",
  "especializacion", "especialista", "maestria", "magister", "doctorado", "carrera", "titulo", "estudios",
  "universitario", "universitaria", "afines", "afin",
]);
const PALABRAS_DE_ENLACE = new Set(["de", "del", "la", "las", "el", "los", "en", "y", "e", "o", "u", "para", "con", "a", "al"]);

/** True si el título no nombra ninguna rama ("Ingeniería", "Tecnología en", "Profesional"). */
export function tituloEsGenerico(titulo: string): boolean {
  const palabras = String(titulo || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((p) => p && !PALABRAS_DE_ENLACE.has(p));
  return palabras.every((p) => PALABRAS_TITULO_GENERICAS.has(p));
}

/** Títulos que pide la vacante; en vacantes viejas, la palabra clave única de profesión. */
export function titulosAceptadosDe(criterios: any): string[] {
  const titulos = (criterios?.titulosAceptados || []).map((t: string) => String(t).trim()).filter(Boolean);
  if (titulos.length) return titulos;
  const anterior = String(criterios?.profesionKeyword || '').trim();
  return anterior ? [anterior] : [];
}

/**
 * Deja una vacante existente lista para editarse con los criterios actuales:
 * traduce el nivel de idioma de la escala anterior (Regular/Bien/Muy bien) y
 * descarta `idiomaHabilidad`, que ya no se evalúa, y convierte la palabra clave
 * de profesión anterior en un título aceptado. Se aplica al abrir el
 * formulario, así ninguna vacante vieja queda con un selector en blanco.
 */
export function normalizarVacanteParaFormulario(vacante) {
  const criterios: any = vacante.criterios || {};
  const { idiomaHabilidad: _idiomaHabilidad, ...restoCriterios } = criterios;
  return {
    ...vacante,
    criterios: {
      ...restoCriterios,
      idiomaNivelMin: normalizarNivelIdioma(criterios.idiomaNivelMin) || NIVELES_IDIOMA[0],
      // Antes había una sola palabra clave de profesión; pasa a ser el primer título aceptado.
      titulosAceptados: criterios.titulosAceptados?.length
        ? criterios.titulosAceptados
        : String(criterios.profesionKeyword || '').trim()
          ? [criterios.profesionKeyword.trim()]
          : [""],
      aceptaAfines: criterios.aceptaAfines ?? false,
      nbcAfines: criterios.nbcAfines || [],
    },
  };
}
