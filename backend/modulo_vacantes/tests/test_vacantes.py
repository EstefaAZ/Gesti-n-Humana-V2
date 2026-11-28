# ==============================================================
# modulo_vacantes / tests/test_vacantes.py
# ==============================================================

import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from fastapi.testclient import TestClient
import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.config import settings
from app.main import app

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


def token_para(rol: str, sub: str = "user-123", nombre: str = "Ana Gestora") -> str:
    """Simula el token que emitiría el módulo Login (mismo SECRET_KEY/ALGORITHM)."""
    payload = {"sub": sub, "rol": rol, "email": f"{sub}@example.com", "nombre": nombre}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


HEADERS_GESTOR = {"Authorization": f"Bearer {token_para('gestor_humano')}"}
HEADERS_CANDIDATO = {"Authorization": f"Bearer {token_para('candidato')}"}
HEADERS_ADMIN = {"Authorization": f"Bearer {token_para('admin')}"}

VACANTE_VALIDA = {
    "proceso_no": "2026-014",
    "cargo": "Analista de Gestión Humana",
    "area": "Talento Humano",
    "plazas": 1,
    "criterios": {
        "nivel_educativo_min": "Universitario",
        "graduado_requerido": True,
        "titulos_aceptados": ["Psicología", "Administración de empresas"],
        "experiencia_min_anios": 2,
    },
}


def test_health_check():
    assert client.get("/health").json()["estado"] == "saludable"


def test_listar_publicas_vacio_al_inicio():
    r = client.get("/api/v1/vacantes")
    assert r.status_code == 200
    assert r.json() == []


def test_crear_vacante_sin_token_es_rechazada():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA)
    assert r.status_code == 401


def test_crear_vacante_con_rol_candidato_es_rechazada():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_CANDIDATO)
    assert r.status_code == 403


def test_crear_vacante_con_rol_gestor_humano_exitoso():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    assert r.status_code == 201
    data = r.json()
    assert data["cargo"] == VACANTE_VALIDA["cargo"]
    assert data["criterios"]["experiencia_min_anios"] == 2
    assert data["esta_cerrada"] is False
    assert data["creada_por_nombre"] == "Ana Gestora"


def test_vacante_en_borrador_no_aparece_en_listado_publico_pero_si_en_admin():
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "borrador"}, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]

    r_publico = client.get("/api/v1/vacantes")
    assert all(v["id"] != vacante_id for v in r_publico.json())

    r_admin = client.get("/api/v1/vacantes/admin/todas", headers=HEADERS_GESTOR)
    assert any(v["id"] == vacante_id for v in r_admin.json())

    r_detalle_publico = client.get(f"/api/v1/vacantes/{vacante_id}")
    assert r_detalle_publico.status_code == 404


def test_solo_las_publicadas_abiertas_aparecen_en_el_listado_de_candidatos():
    ids_ocultos = []
    for estado in ("borrador", "en_proceso", "cancelada_desierta", "cerrada"):
        r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": estado}, headers=HEADERS_GESTOR)
        ids_ocultos.append(r.json()["id"])

    r_publicada = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "publicada"}, headers=HEADERS_GESTOR)

    ids_publico = {v["id"] for v in client.get("/api/v1/vacantes").json()}
    assert r_publicada.json()["id"] in ids_publico
    for id_oculto in ids_ocultos:
        assert id_oculto not in ids_publico


def test_publicada_con_fecha_de_cierre_vencida_no_aparece_en_el_listado():
    r = client.post(
        "/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "publicada", "fecha_cierre": "2020-01-01"}, headers=HEADERS_GESTOR
    )
    ids_publico = {v["id"] for v in client.get("/api/v1/vacantes").json()}
    assert r.json()["id"] not in ids_publico


def test_vacante_cerrada_sigue_abriendo_por_enlace_directo():
    # Quien tenga el enlace (o una notificación) ve el detalle con su aviso de cierre.
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "cerrada"}, headers=HEADERS_GESTOR)
    detalle = client.get(f"/api/v1/vacantes/{r.json()['id']}")
    assert detalle.status_code == 200
    assert detalle.json()["esta_cerrada"] is True


def test_admin_todas_requiere_rol_gestion():
    r = client.get("/api/v1/vacantes/admin/todas", headers=HEADERS_CANDIDATO)
    assert r.status_code == 403


def test_actualizar_vacante():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]

    datos_actualizados = {**VACANTE_VALIDA, "cargo": "Analista Senior de Gestión Humana"}
    r2 = client.put(f"/api/v1/vacantes/{vacante_id}", json=datos_actualizados, headers=HEADERS_GESTOR)
    assert r2.status_code == 200
    assert r2.json()["cargo"] == "Analista Senior de Gestión Humana"


def test_cambiar_estado():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    assert r.json()["estado"] == "publicada"  # valor por defecto

    r2 = client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "en_proceso"}, headers=HEADERS_GESTOR)
    assert r2.status_code == 200
    assert r2.json()["estado"] == "en_proceso"

    r3 = client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "cerrada"}, headers=HEADERS_GESTOR)
    assert r3.json()["estado"] == "cerrada"


def test_cambiar_estado_rechaza_valor_invalido():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    r2 = client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "no_existe"}, headers=HEADERS_GESTOR)
    assert r2.status_code == 422


def test_cambiar_estado_requiere_rol_gestion():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    r2 = client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "cerrada"}, headers=HEADERS_CANDIDATO)
    assert r2.status_code == 403


def test_eliminar_vacante():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]

    r2 = client.delete(f"/api/v1/vacantes/{vacante_id}", headers=HEADERS_GESTOR)
    assert r2.status_code == 204

    r3 = client.get(f"/api/v1/vacantes/admin/{vacante_id}", headers=HEADERS_GESTOR)
    assert r3.status_code == 404


def test_vacante_con_fecha_cierre_pasada_se_detecta_cerrada():
    ayer = (date.today() - timedelta(days=1)).isoformat()
    datos = {**VACANTE_VALIDA, "fecha_cierre": ayer, "hora_cierre": "16:00"}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.json()["esta_cerrada"] is True


def test_vacante_con_fecha_cierre_futura_no_esta_cerrada():
    manana = (date.today() + timedelta(days=1)).isoformat()
    datos = {**VACANTE_VALIDA, "fecha_cierre": manana}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.json()["esta_cerrada"] is False


def test_vacante_con_fecha_apertura_futura_marca_aun_no_abre():
    manana = (date.today() + timedelta(days=1)).isoformat()
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_apertura": manana}, headers=HEADERS_GESTOR)
    assert r.json()["aun_no_abre"] is True


def test_vacante_con_fecha_apertura_pasada_no_marca_aun_no_abre():
    ayer = (date.today() - timedelta(days=1)).isoformat()
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_apertura": ayer}, headers=HEADERS_GESTOR)
    assert r.json()["aun_no_abre"] is False


def test_vacante_sin_fecha_apertura_no_marca_aun_no_abre():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    assert r.json()["aun_no_abre"] is False


def test_cerrar_manualmente_bloquea_aunque_la_fecha_de_cierre_no_haya_llegado():
    # Bug de regresión: antes, cambiar el estado a "cerrada" a mano NO
    # bloqueaba postulaciones si la fecha de cierre todavía no había pasado
    # — el candidato la seguía viendo como abierta y se podía inscribir.
    manana = (date.today() + timedelta(days=1)).isoformat()
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_cierre": manana}, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    assert r.json()["esta_cerrada"] is False  # todavía no, la fecha no ha llegado

    r_cerrar = client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "cerrada"}, headers=HEADERS_GESTOR)
    assert r_cerrar.json()["esta_cerrada"] is True  # ahora sí, se cerró a mano

    r_detalle_publico = client.get(f"/api/v1/vacantes/{vacante_id}")
    assert r_detalle_publico.json()["esta_cerrada"] is True  # el candidato también debe verla cerrada


def test_cancelada_desierta_tambien_cuenta_como_cerrada():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "cancelada_desierta"}, headers=HEADERS_GESTOR)
    r_admin = client.get(f"/api/v1/vacantes/admin/{vacante_id}", headers=HEADERS_GESTOR)
    assert r_admin.json()["esta_cerrada"] is True


def test_estadisticas_requiere_rol_gestion():
    r = client.get("/api/v1/vacantes/admin/estadisticas", headers=HEADERS_CANDIDATO)
    assert r.status_code == 403


def test_vacante_guarda_y_devuelve_la_descripcion():
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "descripcion": "Buscamos un perfil analítico con experiencia en tratamiento de aguas."}, headers=HEADERS_GESTOR)
    assert r.status_code == 201
    assert r.json()["descripcion"] == "Buscamos un perfil analítico con experiencia en tratamiento de aguas."

    vacante_id = r.json()["id"]
    r_publico = client.get(f"/api/v1/vacantes/{vacante_id}")
    assert r_publico.json()["descripcion"] == "Buscamos un perfil analítico con experiencia en tratamiento de aguas."


def test_estadisticas_devuelve_conteos_reales():
    ayer = (date.today() - timedelta(days=1)).isoformat()
    manana = (date.today() + timedelta(days=1)).isoformat()

    client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)  # publicada, abierta
    client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "borrador"}, headers=HEADERS_GESTOR)  # no publicada
    client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_cierre": ayer}, headers=HEADERS_GESTOR)  # cerrada por fecha
    client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_cierre": manana}, headers=HEADERS_GESTOR)  # abierta
    client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "en_proceso"}, headers=HEADERS_GESTOR)
    client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "cancelada_desierta"}, headers=HEADERS_GESTOR)

    r = client.get("/api/v1/vacantes/admin/estadisticas", headers=HEADERS_GESTOR)
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 6
    # La del "ayer" ya no cuenta como publicada: al consultar se guarda como "cerrada".
    assert data["activas"] == 2  # publicadas y vigentes
    assert data["ocultas"] == 4
    assert data["cerradas"] == 2  # la del "ayer" + la "cancelada_desierta" (también cuenta como cerrada)
    assert data["abiertas"] == 4
    assert len(data["recientes"]) <= 5

    assert data["por_estado"]["publicada"] == 2
    assert data["por_estado"]["borrador"] == 1
    assert data["por_estado"]["en_proceso"] == 1
    assert data["por_estado"]["cancelada_desierta"] == 1
    assert data["por_estado"]["cerrada"] == 1  # la del "ayer": venció su fecha de cierre
    assert sum(data["por_estado"].values()) == 6


def test_auditoria_requiere_rol_admin_no_solo_gestion():
    r = client.get("/api/v1/vacantes/admin/auditoria/eventos", headers=HEADERS_GESTOR)
    assert r.status_code == 403  # gestor_humano no basta, esto es solo para admin

    r_candidato = client.get("/api/v1/vacantes/admin/auditoria/eventos", headers=HEADERS_CANDIDATO)
    assert r_candidato.status_code == 403


def test_auditoria_registra_creacion_edicion_cambio_estado_y_eliminar():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]

    client.put(f"/api/v1/vacantes/{vacante_id}", json={**VACANTE_VALIDA, "cargo": "Cargo Editado"}, headers=HEADERS_GESTOR)
    client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "borrador"}, headers=HEADERS_GESTOR)
    client.delete(f"/api/v1/vacantes/{vacante_id}", headers=HEADERS_GESTOR)

    r_auditoria = client.get("/api/v1/vacantes/admin/auditoria/eventos", headers=HEADERS_ADMIN)
    assert r_auditoria.status_code == 200
    tipos = [e["tipo"] for e in r_auditoria.json()]
    assert "vacante_creada" in tipos
    assert "vacante_actualizada" in tipos
    assert "vacante_cambio_estado" in tipos
    assert "vacante_eliminada" in tipos


def test_auditoria_describe_el_estado_nuevo():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]

    client.patch(f"/api/v1/vacantes/{vacante_id}/estado", json={"estado": "cancelada_desierta"}, headers=HEADERS_GESTOR)

    r_auditoria = client.get("/api/v1/vacantes/admin/auditoria/eventos", headers=HEADERS_ADMIN)
    evento = next(e for e in r_auditoria.json() if e["tipo"] == "vacante_cambio_estado")
    # La descripción usa el nombre legible del estado, no el valor interno.
    assert "Cancelada/Desierta" in evento["descripcion"]


def test_permite_hasta_5_certificaciones_requeridas():
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "certificaciones_keywords": ["SST", "Alturas", "Espacios confinados", "Soldadura", "Manejo defensivo"]}}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.status_code == 201
    assert len(r.json()["criterios"]["certificaciones_keywords"]) == 5


def test_rechaza_mas_de_5_certificaciones_requeridas():
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "certificaciones_keywords": ["a", "b", "c", "d", "e", "f"]}}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.status_code == 422


def test_subir_documento_pdf_y_descargarlo():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    assert r.json()["tiene_documento_pdf"] is False

    pdf_falso = b"%PDF-1.4 contenido de prueba"
    r_subir = client.post(
        f"/api/v1/vacantes/{vacante_id}/documento",
        files={"archivo": ("convocatoria.pdf", pdf_falso, "application/pdf")},
        headers=HEADERS_GESTOR,
    )
    assert r_subir.status_code == 200
    assert r_subir.json()["tiene_documento_pdf"] is True

    r_descarga = client.get(f"/api/v1/vacantes/{vacante_id}/documento")
    assert r_descarga.status_code == 200
    assert r_descarga.content == pdf_falso
    assert r_descarga.headers["content-type"] == "application/pdf"


def test_subir_documento_rechaza_archivos_que_no_son_pdf():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    r_subir = client.post(
        f"/api/v1/vacantes/{vacante_id}/documento",
        files={"archivo": ("nota.txt", b"hola", "text/plain")},
        headers=HEADERS_GESTOR,
    )
    assert r_subir.status_code == 400


def test_subir_documento_requiere_rol_gestion():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    r_subir = client.post(
        f"/api/v1/vacantes/{vacante_id}/documento",
        files={"archivo": ("convocatoria.pdf", b"%PDF-1.4", "application/pdf")},
        headers=HEADERS_CANDIDATO,
    )
    assert r_subir.status_code == 403


def test_descargar_documento_de_vacante_no_visible_da_404():
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "borrador"}, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    client.post(
        f"/api/v1/vacantes/{vacante_id}/documento",
        files={"archivo": ("convocatoria.pdf", b"%PDF-1.4", "application/pdf")},
        headers=HEADERS_GESTOR,
    )
    r_descarga = client.get(f"/api/v1/vacantes/{vacante_id}/documento")
    assert r_descarga.status_code == 404  # candidato no puede ver el PDF de un borrador


def test_descargar_documento_sin_subir_da_404():
    r = client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR)
    vacante_id = r.json()["id"]
    r_descarga = client.get(f"/api/v1/vacantes/{vacante_id}/documento")
    assert r_descarga.status_code == 404


# ---------------------------------------------------------------
# Cierre automático por fecha y estado del proceso (para Candidatos)
# ---------------------------------------------------------------

def test_publicada_con_fecha_vencida_queda_guardada_como_cerrada():
    ayer = (date.today() - timedelta(days=1)).isoformat()
    vid = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_cierre": ayer}, headers=HEADERS_GESTOR).json()["id"]

    # Al consultarla (admin, pública o estadísticas) ya figura como "cerrada", no "publicada".
    assert client.get(f"/api/v1/vacantes/admin/{vid}", headers=HEADERS_GESTOR).json()["estado"] == "cerrada"
    assert client.get(f"/api/v1/vacantes/{vid}").json()["estado"] == "cerrada"
    stats = client.get("/api/v1/vacantes/admin/estadisticas", headers=HEADERS_GESTOR).json()
    assert stats["por_estado"]["cerrada"] == 1
    assert stats["por_estado"]["publicada"] == 0


def test_publicada_vigente_y_en_proceso_vencida_no_cambian_solas():
    manana = (date.today() + timedelta(days=1)).isoformat()
    ayer = (date.today() - timedelta(days=1)).isoformat()
    vigente = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_cierre": manana}, headers=HEADERS_GESTOR).json()["id"]
    en_proceso = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "fecha_cierre": ayer, "estado": "en_proceso"}, headers=HEADERS_GESTOR).json()["id"]

    assert client.get(f"/api/v1/vacantes/admin/{vigente}", headers=HEADERS_GESTOR).json()["estado"] == "publicada"
    # "en_proceso" lo maneja Gestión Humana: el vencimiento no la cambia.
    assert client.get(f"/api/v1/vacantes/admin/{en_proceso}", headers=HEADERS_GESTOR).json()["estado"] == "en_proceso"


def test_estado_proceso_incluye_vacantes_ocultas_para_candidatos():
    vid = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "estado": "en_proceso"}, headers=HEADERS_GESTOR).json()["id"]

    # La ruta pública no la muestra…
    assert client.get(f"/api/v1/vacantes/{vid}").status_code == 404
    # …pero el estado del proceso sí, con cualquier sesión válida (Candidatos lo usa con el token del candidato).
    r = client.get(f"/api/v1/vacantes/{vid}/estado-proceso", headers=HEADERS_CANDIDATO)
    assert r.status_code == 200
    datos = r.json()
    assert {k: datos[k] for k in ("id", "estado", "esta_cerrada")} == {"id": vid, "estado": "en_proceso", "esta_cerrada": False}
    # Fecha y hora de cierre: datos públicos que "Mis postulaciones" muestra al candidato.
    assert set(datos) == {"id", "estado", "esta_cerrada", "fecha_cierre", "hora_cierre"}


def test_estado_proceso_requiere_sesion_y_404_si_no_existe():
    assert client.get("/api/v1/vacantes/no-existe/estado-proceso").status_code == 401
    assert client.get("/api/v1/vacantes/no-existe/estado-proceso", headers=HEADERS_CANDIDATO).status_code == 404



# Toda vacante exige estudios y experiencia; los conocimientos son opcionales.
def test_crear_vacante_sin_nivel_educativo_es_rechazado():
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "nivel_educativo_min": ""}}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.status_code == 422
    assert "nivel educativo" in r.text


def test_crear_vacante_sin_experiencia_minima_es_rechazado():
    criterios = {k: v for k, v in VACANTE_VALIDA["criterios"].items() if k != "experiencia_min_anios"}
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "criterios": criterios}, headers=HEADERS_GESTOR)
    assert r.status_code == 422
    assert "experiencia" in r.text


def test_crear_vacante_con_cero_anios_de_experiencia_es_valido():
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "experiencia_min_anios": 0}}
    assert client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR).status_code == 201


def test_crear_vacante_sin_conocimientos_complementarios_es_valido():
    # VACANTE_VALIDA no pide idioma, certificaciones ni profesión.
    assert client.post("/api/v1/vacantes", json=VACANTE_VALIDA, headers=HEADERS_GESTOR).status_code == 201



def test_vacante_guarda_titulos_aceptados_y_nucleos_afines():
    criterios = {**VACANTE_VALIDA["criterios"], "titulos_aceptados": [" logística ", "mecánica automotriz", ""],
                 "acepta_afines": True, "nbc_afines": ["831", "69", "831"]}
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "criterios": criterios}, headers=HEADERS_GESTOR)
    assert r.status_code == 201
    c = r.json()["criterios"]
    assert c["titulos_aceptados"] == ["logística", "mecánica automotriz"]
    assert c["acepta_afines"] is True
    assert c["nbc_afines"] == ["831", "69"]


def test_vacante_rechaza_nucleo_afin_que_no_es_codigo():
    criterios = {**VACANTE_VALIDA["criterios"], "acepta_afines": True, "nbc_afines": ["Administración"]}
    r = client.post("/api/v1/vacantes", json={**VACANTE_VALIDA, "criterios": criterios}, headers=HEADERS_GESTOR)
    assert r.status_code == 422



# La profesión es obligatoria y debe nombrar la rama.
def test_crear_vacante_sin_titulos_aceptados_es_rechazado():
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "titulos_aceptados": []}}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.status_code == 422
    assert "título aceptado" in r.text


@pytest.mark.parametrize("titulo", ["Ingeniería", "ingeniero", "Tecnología en", "Profesional", "Técnico o tecnólogo"])
def test_titulo_que_no_nombra_la_rama_es_rechazado(titulo):
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "titulos_aceptados": [titulo]}}
    r = client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR)
    assert r.status_code == 422
    assert "muy general" in r.text


@pytest.mark.parametrize("titulo", ["Ingeniería de sistemas", "Tecnología en gestión logística", "Mecánica automotriz"])
def test_titulo_con_rama_es_valido(titulo):
    datos = {**VACANTE_VALIDA, "criterios": {**VACANTE_VALIDA["criterios"], "titulos_aceptados": [titulo]}}
    assert client.post("/api/v1/vacantes", json=datos, headers=HEADERS_GESTOR).status_code == 201
