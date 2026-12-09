#!/usr/bin/env python3
# ==============================================================
# scripts/poblar_datos_prueba_v3.py
#
# Tercer lote de datos de prueba, pensado para probar ESTUDIOS y PROFESION:
#   - nivel educativo minimo (Tecnico, Tecnologo, Universitario, Postgrado)
#   - graduado requerido / no requerido
#   - titulos aceptados exactos (con tildes, mayusculas, genero distinto)
#   - titulos "o afines" por Nucleos Basicos del Conocimiento (NBC)
#   - titulo de un nucleo que NO es afin
#   - titulo que el catalogo NBC no reconoce (revisar a mano)
#   - sobrecalificado (nivel por encima del pedido)
#
# Hace tres cosas:
#   1. Crea 6 vacantes nuevas con todos los campos del formulario.
#   2. Reabre las vacantes anteriores (cerradas): nuevas fechas, estado
#      "publicada" y titulos aceptados, que hoy son obligatorios.
#   3. Crea candidatos nuevos con perfil completo y postula a cada uno a UNA
#      vacante (nueva o reabierta): un candidato solo puede estar en un
#      proceso de seleccion a la vez.
#
# Se puede correr de nuevo sin duplicar: reutiliza las vacantes por numero
# de proceso y salta a los candidatos que ya estan postulados.
#
# Uso (con los 3 backends arriba en 9000/9001/9002):
#   python scripts\poblar_datos_prueba_v3.py --admin-password TU_CLAVE
#   (o define la variable de entorno ADMIN_PASSWORD)
# ==============================================================

import argparse
import os
import sys
import time
from datetime import date, timedelta

# Reutiliza las utilidades del lote 2 (peticiones, perfil, constructores).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from poblar_datos_prueba_v2 import (  # noqa: E402
    CANDIDATOS, CLAVE_CANDIDATOS, VACANTES, _req, certificacion, con_familiar, curso, estudio, exp,
    idioma, sin_conflicto,
)
import poblar_datos_prueba_v2 as v2  # noqa: E402

HOY = date.today()
APERTURA = HOY.isoformat()
CIERRE = (HOY + timedelta(days=30)).isoformat()

_ULTIMO_LOGIN = [0.0]
_login_original = v2.login


def login(email, password):
    # Limite de login: 10 por minuto. Se espacian ~7 s para no chocar.
    transcurrido = time.time() - _ULTIMO_LOGIN[0]
    if transcurrido < 7:
        time.sleep(7 - transcurrido)
    _ULTIMO_LOGIN[0] = time.time()
    return _login_original(email, password)


v2.login = login  # registrar_y_login del lote 2 tambien respeta el limite


def personales(celular, cedula_de, nacimiento, ciudad_nac, depto_nac, direccion, municipio, depto_res, tel,
               estado_civil="Soltero(a)", hijos="0", clases=(), vehiculo="no", fecha_tarjeta="2020-01-01"):
    d = v2.personales(celular, cedula_de, nacimiento, ciudad_nac, depto_nac, direccion, municipio, depto_res, tel,
                      estado_civil, hijos, "si" if clases else "no", ", ".join(clases), vehiculo, fecha_tarjeta)
    d["licencia_clases"] = list(clases)
    return d


def completar_perfil(token, nombre, cedula, correo, registros, experiencia, conflicto, profesion, tarjeta, datos):
    body = {
        "datos_personales": {
            "nombreCompleto": nombre, "cedula": cedula, "cedulaDe": datos["cedula_de"],
            "fechaNacimiento": datos["fecha_nacimiento"], "ciudadNacimiento": datos["ciudad_nacimiento"],
            "deptoNacimiento": datos["depto_nacimiento"], "paisNacimiento": "Colombia",
            "correo": correo, "direccion": datos["direccion"], "municipio": datos["municipio"],
            "deptoResidencia": datos["depto_residencia"], "telResidencia": datos["tel_residencia"],
            "celular": datos["celular"], "estadoCivil": datos["estado_civil"], "numHijos": datos["num_hijos"],
            "licencia": datos["licencia"], "licenciaClase": datos["licencia_clase"],
            "licenciaClases": datos["licencia_clases"],
            "tieneVehiculo": datos["tiene_vehiculo"], "tarjetaProfesional": tarjeta,
            "profesion": profesion, "fechaTarjeta": datos["fecha_tarjeta"],
        },
        "registros_ii": registros,
        "experiencia": experiencia,
        "conflicto": conflicto,
        "documentos_adjuntos": v2.documentos_dummy(),
        "autorizacion": {"acepta": True, "nombre_completo": nombre},
    }
    status, data = _req("PUT", f"{CANDIDATOS}/api/v1/perfiles/me", body, token)
    if status != 200:
        print(f"  ⚠️  No se pudo guardar el perfil de {nombre}: {data}")
        return False
    return True


def inscribirme(token, vacante_id):
    status, data = _req("POST", f"{CANDIDATOS}/api/v1/solicitudes/inscribirme", {"vacante_id": vacante_id}, token)
    if status == 201:
        return data["radicado"], None
    return None, data.get("detail") if isinstance(data, dict) else data


_EXISTENTES = {}


def crear_vacante(token, **campos):
    """Crea la vacante, o devuelve la que ya existe con el mismo proceso_no
    (proceso_no no es unico en la base: sin esto, correr el script dos veces la duplicaria)."""
    if not _EXISTENTES:
        st, todas = _req("GET", f"{VACANTES}/api/v1/vacantes/admin/todas", token=token)
        _EXISTENTES.update({v["proceso_no"]: v["id"] for v in (todas if st == 200 else [])})
    if campos["proceso_no"] in _EXISTENTES:
        return _EXISTENTES[campos["proceso_no"]]
    campos.setdefault("fecha_apertura", APERTURA)
    campos.setdefault("fecha_cierre", CIERRE)
    campos.setdefault("estado", "publicada")
    status, data = _req("POST", f"{VACANTES}/api/v1/vacantes", campos, token)
    if status != 201:
        print(f"  ⚠️  No se pudo crear '{campos['cargo']}': {data}")
        return None
    return data["id"]


def reabrir_vacante(token, vacante, criterios_nuevos, hora_cierre=None):
    """PUT con la vacante completa: estado publicada, fechas nuevas y criterios con titulos."""
    campos = {k: vacante.get(k) for k in (
        "proceso_no", "cargo", "descripcion", "area", "salario", "tipo_vinculacion", "sede", "plazas",
        "hora_cierre", "publico_objetivo", "conocimientos_complementarios", "requisitos_obligatorios")}
    criterios = dict(vacante.get("criterios") or {})
    criterios.pop("profesion_keyword", None)  # reemplazado por titulos_aceptados
    criterios.update(criterios_nuevos)
    campos.update(fecha_apertura=APERTURA, fecha_cierre=CIERRE, estado="publicada", criterios=criterios)
    if hora_cierre:
        campos["hora_cierre"] = hora_cierre
    status, data = _req("PUT", f"{VACANTES}/api/v1/vacantes/{vacante['id']}", campos, token)
    if status != 200:
        print(f"  ⚠️  No se pudo reabrir '{vacante['cargo']}': {data}")
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description="Datos de prueba v3: estudios, profesion y afines")
    parser.add_argument("--admin-email", default="admin@aguasnacionalesepm.com")
    parser.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD"))
    parser.add_argument("--lote", type=int, default=3)
    args = parser.parse_args()
    if not args.admin_password:
        parser.error("falta la clave del admin: usa --admin-password TU_CLAVE o define ADMIN_PASSWORD")
    lote = args.lote

    token_admin = login(args.admin_email, args.admin_password)
    if not token_admin:
        print(f"No se pudo iniciar sesion con {args.admin_email}. Revisa la clave y que Login (9000) este arriba.")
        sys.exit(1)
    print("Sesion de admin iniciada.\n")

    def proceso(n):
        return f"2026-P{lote:02d}-{n:02d}"

    # ----------------------------------------------------------
    # 1. Vacantes nuevas
    # ----------------------------------------------------------
    print("=== 1. Creando vacantes nuevas ===")
    nuevas = {}

    nuevas["logistica"] = crear_vacante(
        token_admin, proceso_no=proceso(1), cargo="Tecnologo en Logistica de Almacen",
        descripcion="Control de inventarios de tuberia, accesorios y materiales en el almacen central y despachos a obra.",
        area="Logistica", sede="Medellin", plazas=2, salario="2.900.000", tipo_vinculacion="Término fijo",
        publico_objetivo="Externo", hora_cierre="17:00",
        requisitos_obligatorios="Titulo de tecnologo en logistica o afines y un año de experiencia en almacen.",
        conocimientos_complementarios="Manejo de inventarios, Excel intermedio y un ERP (SAP deseable).",
        criterios={"nivel_educativo_min": "Tecnólogo", "graduado_requerido": True,
                   "titulos_aceptados": ["Logística"], "acepta_afines": True, "nbc_afines": ["69"],
                   "experiencia_min_anios": 1, "certificaciones_keywords": ["Excel"]},
    )
    nuevas["sistemas"] = crear_vacante(
        token_admin, proceso_no=proceso(2), cargo="Ingeniero de Sistemas de Informacion",
        descripcion="Soporte y desarrollo de los sistemas de informacion comercial y de facturacion.",
        area="Tecnologia e Innovacion", sede="Medellin", plazas=1, salario="6.200.000",
        tipo_vinculacion="Término indefinido", publico_objetivo="Ambos", hora_cierre="17:00",
        requisitos_obligatorios="Ingeniero de sistemas, informatico o afines, graduado, con dos años de experiencia.",
        conocimientos_complementarios="SQL, Python o Java, integracion de APIs. Ingles intermedio.",
        criterios={"nivel_educativo_min": "Universitario", "graduado_requerido": True,
                   "titulos_aceptados": ["Ingeniería de sistemas", "Ingeniería informática"],
                   "acepta_afines": True, "nbc_afines": ["827", "829"], "experiencia_min_anios": 2,
                   "idioma_requerido": "Ingles", "idioma_nivel_min": "Intermedio"},
    )
    nuevas["mantenimiento"] = crear_vacante(
        token_admin, proceso_no=proceso(3), cargo="Tecnico en Mantenimiento Electromecanico",
        descripcion="Mantenimiento preventivo y correctivo de bombas, motores y tableros en estaciones de bombeo.",
        area="Operaciones", sede="Bello", plazas=3, salario="2.400.000", tipo_vinculacion="Término fijo",
        publico_objetivo="Externo", hora_cierre="16:00",
        requisitos_obligatorios="Tecnico en mantenimiento electromecanico o afines y dos años de experiencia.",
        conocimientos_complementarios="Lectura de planos electricos, alineacion de ejes, trabajo en alturas.",
        criterios={"nivel_educativo_min": "Técnico", "graduado_requerido": True,
                   "titulos_aceptados": ["Mantenimiento electromecánico", "Electromecánica"],
                   "acepta_afines": True, "nbc_afines": ["831", "828"], "experiencia_min_anios": 2},
    )
    nuevas["talento"] = crear_vacante(
        token_admin, proceso_no=proceso(4), cargo="Profesional de Talento Humano",
        descripcion="Seleccion, induccion y bienestar del personal de la empresa.",
        area="Gestion Humana", sede="Medellin", plazas=1, salario="4.800.000",
        tipo_vinculacion="Término indefinido", publico_objetivo="Ambos", hora_cierre="17:00",
        requisitos_obligatorios="Psicologo(a) o administrador(a) de empresas, graduado. NO se aceptan afines.",
        conocimientos_complementarios="Pruebas psicotecnicas, entrevistas por competencias, legislacion laboral.",
        criterios={"nivel_educativo_min": "Universitario", "graduado_requerido": True,
                   "titulos_aceptados": ["Psicología", "Administración de empresas"],
                   "acepta_afines": False, "experiencia_min_anios": 2},
    )
    nuevas["ambiental"] = crear_vacante(
        token_admin, proceso_no=proceso(5), cargo="Profesional Ambiental de Proyectos",
        descripcion="Planes de manejo ambiental y permisos de vertimiento para obras de acueducto y alcantarillado.",
        area="Ambiental", sede="Medellin", plazas=1, salario="5.300.000",
        tipo_vinculacion="Término indefinido", publico_objetivo="Externo", hora_cierre="17:00",
        requisitos_obligatorios="Ingeniero ambiental o afines (sanitaria, biologia), con dos años de experiencia.",
        conocimientos_complementarios="Licenciamiento ambiental, permisos de vertimiento y ocupacion de cauce.",
        criterios={"nivel_educativo_min": "Universitario", "graduado_requerido": True,
                   "titulos_aceptados": ["Ingeniería ambiental"], "acepta_afines": True,
                   "nbc_afines": ["820", "934"], "experiencia_min_anios": 2},
    )
    nuevas["contador"] = crear_vacante(
        token_admin, proceso_no=proceso(6), cargo="Contador Publico",
        descripcion="Contabilidad bajo NIIF, conciliaciones e informes a la Contaduria General de la Nacion.",
        area="Financiera", sede="Medellin", plazas=1, salario="5.600.000",
        tipo_vinculacion="Término indefinido", publico_objetivo="Externo", hora_cierre="17:00",
        requisitos_obligatorios="Contador publico con tarjeta profesional vigente y tres años de experiencia.",
        conocimientos_complementarios="NIIF para entidades publicas, impuestos, SAP FI.",
        criterios={"nivel_educativo_min": "Universitario", "graduado_requerido": True,
                   "titulos_aceptados": ["Contaduría pública"], "acepta_afines": True,
                   "nbc_afines": ["612", "611"], "experiencia_min_anios": 3,
                   "certificaciones_keywords": ["NIIF"]},
    )
    for clave, vid in nuevas.items():
        print(f"  {clave:<14} -> {vid}")

    # ----------------------------------------------------------
    # 2. Reabrir vacantes anteriores
    # ----------------------------------------------------------
    print("\n=== 2. Reabriendo vacantes anteriores ===")
    # Titulos aceptados por proceso (hoy son obligatorios al editar).
    criterios_reapertura = {
        "2026-PRUEBA-01": {"titulos_aceptados": ["Ingeniería ambiental", "Gestión ambiental"],
                           "acepta_afines": True, "nbc_afines": ["820"]},
        "2026-PRUEBA-02": {"nivel_educativo_min": "Técnico", "experiencia_min_anios": 1,
                           "titulos_aceptados": ["Procesos industriales", "Operación de plantas"],
                           "acepta_afines": True, "nbc_afines": ["830", "820"]},
        "2026-PRUEBA-03": {"titulos_aceptados": ["Ingeniería civil"], "acepta_afines": True, "nbc_afines": ["825"]},
        "2026-PRUEBA-04": {"nivel_educativo_min": "Técnico", "experiencia_min_anios": 0,
                           "titulos_aceptados": ["Asistencia administrativa", "Gestión administrativa"],
                           "acepta_afines": True, "nbc_afines": ["69"]},
        "2026-PRUEBA-05": {"titulos_aceptados": ["Ingeniería de sistemas", "Estadística"],
                           "acepta_afines": True, "nbc_afines": ["827", "937"]},
        "2026-P02-01": {"titulos_aceptados": ["Derecho"], "acepta_afines": False},
        "2026-P02-02": {"titulos_aceptados": ["Ingeniería de sistemas", "Ingeniería industrial"],
                        "acepta_afines": True, "nbc_afines": ["827", "830"]},
        "2026-P02-03": {"titulos_aceptados": ["Seguridad y salud en el trabajo", "Salud ocupacional"],
                        "acepta_afines": True, "nbc_afines": ["450", "830"]},
        "2026-P02-04": {"nivel_educativo_min": "Universitario", "graduado_requerido": False,
                        "experiencia_min_anios": 0, "titulos_aceptados": ["Ingeniería civil"]},
        "2026-P02-05": {"titulos_aceptados": ["Ingeniería civil", "Ingeniería sanitaria"],
                        "acepta_afines": True, "nbc_afines": ["825", "820"]},
    }
    status, todas = _req("GET", f"{VACANTES}/api/v1/vacantes/admin/todas", token=token_admin)
    if status != 200:
        print(f"  ⚠️  No se pudieron listar las vacantes: {todas}")
        todas = []
    por_proceso = {v["proceso_no"]: v for v in todas}
    reabiertas = {}
    for proc, crit in criterios_reapertura.items():
        vac = por_proceso.get(proc)
        if not vac:
            print(f"  {proc}: no existe, se omite")
            continue
        if reabrir_vacante(token_admin, vac, crit):
            reabiertas[proc] = vac["id"]
            print(f"  {proc} {vac['cargo']:<48} reabierta hasta {CIERRE}")

    V = {**nuevas, **reabiertas}

    # ----------------------------------------------------------
    # 3. Candidatos nuevos
    #    (nombre, correo_base, registros, experiencia, conflicto, personales,
    #     [(vacante, resultado esperado en estudios), ...])
    # ----------------------------------------------------------
    candidatos = [
        ("Manuela Rios Agudelo", "manuela.rios",
         [estudio("Tecnólogo", "Tecnología en Gestión Logística", "SENA", "Itagui", "Antioquia", "2017-01", "2019-06"),
          certificacion("Excel Intermedio", "EXI-44120", "2020-02", "SENA")],
         [exp("Distribuidora La Central SAS", "Itagui", "Antioquia", "Privada", "Almacen y Despachos",
              "Hector Fabio Rua", "6043721100", "Auxiliar de Inventarios", "2019-08-01", "2022-12-31",
              motivo="Mejor oferta"),
          exp("Ferreteria Industrial Antioquena", "Medellin", "Antioquia", "Privada", "Logistica",
              "Gloria Patricia Zea", "6044480022", "Analista de Almacen", "2023-02-01")],
         sin_conflicto(),
         personales("3001112233", "Itagui", "1997-03-11", "Itagui", "Antioquia", "Calle 36 # 50-12",
                    "Itagui", "Antioquia", "6043720011", clases=("A2",)),
         [("logistica", "CUMPLE: titulo exacto (Gestion Logistica contiene Logistica)")]),

        ("Kevin Arango Patino", "kevin.arango",
         [estudio("Tecnólogo", "Tecnología en Gestión Empresarial", "Politecnico Colombiano JIC", "Medellin", "Antioquia", "2016-01", "2018-12")],
         [exp("Comercializadora Andina SAS", "Medellin", "Antioquia", "Privada", "Compras",
              "Luz Dary Henao", "6042214433", "Auxiliar de Compras y Almacen", "2019-02-01")],
         sin_conflicto(),
         personales("3012223344", "Medellin", "1995-10-02", "Medellin", "Antioquia", "Carrera 65 # 98-20",
                    "Medellin", "Antioquia", "6042218877", clases=("A2", "B1"), vehiculo="si"),
         [("logistica", "CUMPLE por AFIN: Gestion Empresarial es NBC 69 Administracion (no cumple Excel)")]),

        ("Yeison Cardona Mesa", "yeison.cardona",
         [estudio("Técnico", "Técnico en Logística", "SENA", "Medellin", "Antioquia", "2018-01", "2018-12")],
         [exp("Transportes Rapidos del Valle", "Medellin", "Antioquia", "Privada", "Bodega",
              "Wilson Alberto Gil", "6042554411", "Auxiliar de Bodega", "2019-03-01")],
         sin_conflicto(),
         personales("3023334455", "Medellin", "1999-01-25", "Caucasia", "Antioquia", "Calle 80 # 52-33",
                    "Medellin", "Antioquia", "6042663322", clases=("C1",)),
         [("logistica", "NO CUMPLE NIVEL: Tecnico (pide Tecnologo) aunque el titulo es de Logistica")]),

        ("Laura Sofia Henao Vargas", "laura.henao",
         [estudio("Universitario", "Ingeniería de Sistemas", "Universidad de Antioquia", "Medellin", "Antioquia", "2012-01", "2017-06"),
          idioma("Ingles", "Avanzado", "Centro Colombo Americano", "2018-11"),
          certificacion("Oracle Certified SQL Associate", "OCA-55102", "2019-05", "Oracle")],
         [exp("Software Andino SAS", "Medellin", "Antioquia", "Privada", "Desarrollo",
              "Mauricio Echeverri", "6044001122", "Desarrolladora", "2017-08-01", "2021-12-31", motivo="Cambio de empresa"),
          exp("Banco Regional de Antioquia", "Medellin", "Antioquia", "Privada", "Tecnologia",
              "Diana Marcela Uribe", "6045106600", "Ingeniera de Sistemas", "2022-01-15")],
         sin_conflicto(),
         personales("3034445566", "Medellin", "1994-06-30", "Medellin", "Antioquia", "Calle 10 # 32-15",
                    "Medellin", "Antioquia", "6043119900", fecha_tarjeta="2017-09-01"),
         [("sistemas", "CUMPLE: titulo exacto")]),

        ("Cristian David Ospina Lara", "cristian.ospina",
         [estudio("Universitario", "Ingeniería Electrónica", "Universidad Pontificia Bolivariana", "Medellin", "Antioquia", "2011-01", "2016-06"),
          idioma("Ingles", "Intermedio", "EAFIT Idiomas", "2017-03")],
         [exp("Telecomunicaciones del Norte", "Bello", "Antioquia", "Privada", "Redes",
              "Jaime Andres Lopez", "6044559900", "Ingeniero de Redes", "2016-09-01")],
         sin_conflicto(),
         personales("3045556677", "Bello", "1992-09-14", "Bello", "Antioquia", "Calle 45 # 60-10",
                    "Bello", "Antioquia", "6044552211", clases=("B1",), vehiculo="si", fecha_tarjeta="2016-10-01"),
         [("sistemas", "CUMPLE por AFIN: Electronica es NBC 829")]),

        ("Juliana Marcela Pineda Ruiz", "juliana.pineda",
         [estudio("Universitario", "Ingeniería Ambiental", "Universidad de Medellin", "Medellin", "Antioquia", "2013-01", "2018-06")],
         [exp("Consultoria Ambiental del Valle", "Medellin", "Antioquia", "Privada", "Licenciamiento",
              "Ana Maria Velez", "6043337788", "Ingeniera Ambiental", "2018-08-01")],
         sin_conflicto(),
         personales("3056667788", "Medellin", "1995-02-20", "Rionegro", "Antioquia", "Carrera 48 # 10-45",
                    "Medellin", "Antioquia", "6043334455", fecha_tarjeta="2018-10-01"),
         [("sistemas", "NO CUMPLE: Ing. Ambiental (NBC 820) no es afin a sistemas")]),

        ("Andres Felipe Zuluaga Ochoa", "andres.zuluaga",
         [estudio("Universitario", "Ingeniería de Software", "Universidad EAFIT", "Medellin", "Antioquia", "2019-01", "2026-12", graduado="no"),
          idioma("Ingles", "Avanzado", "EAFIT Idiomas", "2023-06")],
         [exp("Startup Datos Verdes", "Medellin", "Antioquia", "Privada", "Desarrollo",
              "Simon Restrepo", "6045552233", "Desarrollador Junior", "2022-01-01", dedicacion="Medio tiempo")],
         sin_conflicto(),
         personales("3067778899", "Medellin", "2000-12-05", "Medellin", "Antioquia", "Calle 7 Sur # 42-70",
                    "Medellin", "Antioquia", "6043662211"),
         [("sistemas", "NO CUMPLE NIVEL: no graduado (titulo afin 827 por 'software')")]),

        ("Hernan Dario Velez Toro", "hernan.velez",
         [estudio("Técnico", "Técnico en Mecánica Automotriz", "SENA", "Bello", "Antioquia", "2014-01", "2015-06")],
         [exp("Talleres Unidos SAS", "Bello", "Antioquia", "Privada", "Mantenimiento",
              "Ruben Dario Toro", "6044661122", "Mecanico", "2015-08-01", "2020-12-31", motivo="Cierre del taller"),
          exp("Bombas y Motores Ltda", "Medellin", "Antioquia", "Privada", "Mantenimiento Industrial",
              "Olga Lucia Mesa", "6042889911", "Tecnico de Mantenimiento", "2021-02-01")],
         sin_conflicto(),
         personales("3078889900", "Bello", "1990-04-17", "Yarumal", "Antioquia", "Diagonal 50 # 40-12",
                    "Bello", "Antioquia", "6044662233", "Casado(a)", "2", clases=("A2", "B1", "C2"), vehiculo="si"),
         [("mantenimiento", "CUMPLE por AFIN: Mecanica Automotriz es NBC 831")]),

        ("Oscar Ivan Restrepo Gil", "oscar.restrepo",
         [estudio("Tecnólogo", "Tecnología en Electricidad Industrial", "Instituto Tecnologico Metropolitano", "Medellin", "Antioquia", "2012-01", "2014-12")],
         [exp("Electricos Industriales SAS", "Medellin", "Antioquia", "Privada", "Montajes",
              "Carlos Alberto Rojas", "6043558822", "Tecnologo Electricista", "2015-02-01")],
         sin_conflicto(),
         personales("3089990011", "Medellin", "1991-11-08", "Medellin", "Antioquia", "Calle 30 # 65-22",
                    "Medellin", "Antioquia", "6043551100", clases=("B1",)),
         [("mantenimiento", "CUMPLE por AFIN (NBC 828) con aviso de SOBRECALIFICADO (Tecnologo vs Tecnico)")]),

        ("Brayan Stiven Lopez Mora", "brayan.lopez",
         [estudio("Secundarios", "Bachiller Académico", "Institucion Educativa San Jose", "Bello", "Antioquia", "2010-01", "2015-11"),
          curso("Mantenimiento basico de motores", "2018-05", 40, "SENA")],
         [exp("Lavadero y Taller El Pinar", "Bello", "Antioquia", "Privada", "Mantenimiento",
              "Jhon Jairo Mora", "6044773322", "Ayudante de Mecanica", "2016-02-01")],
         sin_conflicto(),
         personales("3100001122", "Bello", "1998-07-21", "Bello", "Antioquia", "Calle 52 # 45-08",
                    "Bello", "Antioquia", "6044775566", clases=("A2",)),
         [("mantenimiento", "NO CUMPLE NIVEL NI TITULO: solo bachiller")]),

        ("Valeria Gomez Sierra", "valeria.gomez",
         [estudio("Universitario", "PSICOLOGIA", "Universidad San Buenaventura", "Medellin", "Antioquia", "2012-01", "2016-12")],
         [exp("Talento y Gestion SAS", "Medellin", "Antioquia", "Privada", "Seleccion",
              "Marcela Arango", "6043214455", "Psicologa de Seleccion", "2017-02-01")],
         sin_conflicto(),
         personales("3111112233", "Medellin", "1994-05-03", "Medellin", "Antioquia", "Carrera 43 # 5-60",
                    "Medellin", "Antioquia", "6043215566", fecha_tarjeta="2017-03-01"),
         [("talento", "CUMPLE: titulo exacto escrito en MAYUSCULAS y sin tilde")]),

        ("Diana Carolina Munera Rojas", "diana.munera",
         [estudio("Universitario", "Trabajo Social", "Universidad de Antioquia", "Medellin", "Antioquia", "2010-01", "2015-06")],
         [exp("Caja de Compensacion Regional", "Medellin", "Antioquia", "Privada", "Bienestar",
              "Paula Andrea Marin", "6045116622", "Trabajadora Social", "2015-08-01")],
         con_familiar("Tio(a)", "Gustavo Munera", "Supervisor de Redes"),
         personales("3122223344", "Medellin", "1991-08-12", "Envigado", "Antioquia", "Calle 33 # 80-40",
                    "Medellin", "Antioquia", "6043449988", "Casado(a)", "1", fecha_tarjeta="2015-09-01"),
         [("talento", "NO CUMPLE: Trabajo Social no esta en los titulos y la vacante NO acepta afines")]),

        ("Sebastian Mejia Bedoya", "sebastian.mejia",
         [estudio("Universitario", "Biología", "Universidad de Antioquia", "Medellin", "Antioquia", "2011-01", "2016-06"),
          estudio("Postgrado", "Maestría en Ciencias Ambientales", "Universidad de Antioquia", "Medellin", "Antioquia", "2017-01", "2019-06")],
         [exp("Corporacion Ambiental del Rio", "Medellin", "Antioquia", "Mixta", "Monitoreo",
              "Lina Maria Gallego", "6042993344", "Biologo de Campo", "2016-08-01")],
         sin_conflicto(),
         personales("3133334455", "Medellin", "1992-01-30", "Sonson", "Antioquia", "Calle 64 # 51-30",
                    "Medellin", "Antioquia", "6042991122", fecha_tarjeta="2016-08-15"),
         [("ambiental", "CUMPLE por AFIN (Biologia NBC 934; o 'Ambientales' 820) y SOBRECALIFICADO (Postgrado)")]),

        ("Isabel Cristina Uribe Lotero", "isabel.uribe",
         [estudio("Universitario", "Ciencias del Territorio", "Universidad Nacional de Colombia", "Medellin", "Antioquia", "2012-01", "2017-06")],
         [exp("Planeacion Metropolitana", "Medellin", "Antioquia", "Publica", "Ordenamiento Territorial",
              "Felipe Cadavid", "6043852211", "Profesional de Territorio", "2017-09-01")],
         sin_conflicto(),
         personales("3144445566", "Medellin", "1993-09-09", "Medellin", "Antioquia", "Carrera 80 # 45-12",
                    "Medellin", "Antioquia", "6043851100", fecha_tarjeta="2017-10-01"),
         [("ambiental", "NO CUMPLE y 'No se reconocio el area de sus titulos: revisar a mano'")]),

        ("Mauricio Alzate Correa", "mauricio.alzate",
         [estudio("Universitario", "Contaduría Pública", "Universidad de Medellin", "Medellin", "Antioquia", "2008-01", "2013-06"),
          estudio("Postgrado", "Especialización en Revisoría Fiscal", "Universidad EAFIT", "Medellin", "Antioquia", "2015-01", "2015-12"),
          certificacion("Certificacion Internacional en NIIF", "NIIF-88123", "2019-09", "ACCA")],
         [exp("Auditores Asociados SAS", "Medellin", "Antioquia", "Privada", "Revisoria Fiscal",
              "Gloria Ines Correa", "6043115544", "Contador", "2013-08-01")],
         sin_conflicto(),
         personales("3155556677", "Medellin", "1989-02-14", "Medellin", "Antioquia", "Calle 2 Sur # 20-30",
                    "Medellin", "Antioquia", "6043116677", "Casado(a)", "2", clases=("B1",), vehiculo="si",
                    fecha_tarjeta="2013-09-01"),
         [("contador", "CUMPLE: titulo exacto, SOBRECALIFICADO (Postgrado), certificacion NIIF")]),

        ("Natalia Andrea Bustamante Rua", "natalia.bustamante",
         [estudio("Universitario", "Economía", "Universidad Nacional de Colombia", "Medellin", "Antioquia", "2012-01", "2017-06")],
         [exp("Fiduciaria del Pacifico", "Medellin", "Antioquia", "Privada", "Finanzas",
              "Ricardo Leon", "6044223344", "Analista Financiera", "2017-08-01")],
         sin_conflicto(),
         personales("3166667788", "Medellin", "1994-12-01", "Medellin", "Antioquia", "Carrera 70 # 1-20",
                    "Medellin", "Antioquia", "6044221100", fecha_tarjeta="2017-09-15"),
         [("contador", "CUMPLE estudios por AFIN (Economia NBC 611); NO cumple certificacion NIIF")]),

        ("Camilo Andres Ruiz Henao", "camilo.ruiz",
         [estudio("Universitario", "Ingeniería Civil", "Universidad EIA", "Envigado", "Antioquia", "2021-01", "2027-06", graduado="no")],
         [exp("Semillero de Investigacion en Geotecnia EIA", "Envigado", "Antioquia", "Privada", "Investigacion",
              "Carolina Jaramillo", "6043549000", "Auxiliar de Investigacion", "2024-02-01", "2025-06-30",
              dedicacion="Medio tiempo", motivo="Fin del semestre")],
         sin_conflicto(),
         personales("3177778899", "Envigado", "2002-04-10", "Envigado", "Antioquia", "Calle 40 Sur # 30-12",
                    "Envigado", "Antioquia", "6043317788"),
         [("2026-P02-04", "CUMPLE: practicante, la vacante NO exige graduado")]),
    ]

    # ----------------------------------------------------------
    # Candidatos para las vacantes reabiertas y los casos que necesitan
    # otra persona (cada candidato solo puede estar en un proceso a la vez).
    # Perfil corto: cambian los estudios; la experiencia alcanza el minimo.
    # ----------------------------------------------------------
    def simple(nombre, correo_base, estudios, cargo, anios, vacante, esperado, extra=(), celular="3190000000"):
        inicio = date(HOY.year - anios - 1, 2, 1).isoformat()
        return (nombre, correo_base, list(estudios) + list(extra),
                [exp("Empresa de Servicios del Valle", "Medellin", "Antioquia", "Privada", "Operaciones",
                     "Jefe Inmediato", "6044000000", cargo, inicio)],
                sin_conflicto(),
                personales(celular, "Medellin", "1992-05-15", "Medellin", "Antioquia", "Calle 50 # 50-50",
                           "Medellin", "Antioquia", "6044000001"),
                [(vacante, esperado)])

    U, TEC, TGO, POS = "Universitario", "Técnico", "Tecnólogo", "Postgrado"

    def e(nivel, titulo, inicio="2010-01", fin="2015-06", graduado="si", inst="Universidad de Antioquia"):
        return estudio(nivel, titulo, inst, "Medellin", "Antioquia", inicio, fin, graduado)

    candidatos += [
        simple("Gloria Elena Tobon Ruiz", "gloria.tobon", [e(TGO, "Tecnología en Gestión Logística", inst="SENA")],
               "Auxiliar Administrativa", 2, "2026-PRUEBA-04",
               "CUMPLE por AFIN (Gestion Logistica, NBC 69) y SOBRECALIFICADA (Tecnologo vs Tecnico)",
               extra=[certificacion("Excel Basico", "EXB-1001", "2019-03", "SENA")], celular="3190000001"),
        simple("Ana Lucia Perez Gomez", "ana.perez", [e(TEC, "Técnico en Asistencia Administrativa", inst="SENA")],
               "Auxiliar de Oficina", 1, "2026-PRUEBA-04", "CUMPLE: titulo exacto",
               extra=[certificacion("Excel Intermedio", "EXI-1002", "2020-03", "SENA")], celular="3190000002"),
        simple("Jhon Fredy Marin Soto", "jhon.marin", [e(TGO, "Tecnología en Gestión Empresarial", inst="SENA")],
               "Auxiliar de Talento Humano", 3, "talento",
               "NO CUMPLE: nivel Tecnologo (pide Universitario) y Gestion Empresarial no esta en los titulos (sin afines)",
               celular="3190000003"),
        simple("Carolina Restrepo Uribe", "carolina.restrepo", [e(U, "Administración de Empresas", inst="Universidad EAFIT")],
               "Analista de Nomina", 4, "talento", "CUMPLE: titulo exacto", celular="3190000004"),
        simple("Mateo Giraldo Arias", "mateo.giraldo", [e(U, "Ingeniería de Sistemas")], "Analista de Datos", 4,
               "2026-PRUEBA-05", "CUMPLE: titulo exacto (tiene ingles, Excel y Power BI)",
               extra=[idioma("Ingles", "Intermedio", "Colombo Americano", "2018-01"),
                      certificacion("Excel Avanzado", "EXA-1005", "2019-01", "SENA"),
                      certificacion("Power BI Data Analyst", "PL300-1005", "2021-01", "Microsoft")],
               celular="3190000005"),
        simple("Paola Andrea Castano Velez", "paola.castano", [e(U, "Estadística", inst="Universidad Nacional de Colombia")],
               "Estadistica", 4, "2026-PRUEBA-05", "CUMPLE: titulo exacto (Estadistica)", celular="3190000006"),
        simple("Ricardo Henao Bermudez", "ricardo.henao", [e(U, "Ingeniería Informática", inst="Politecnico Colombiano JIC")],
               "Analista BI", 3, "2026-P02-02", "CUMPLE por AFIN: Informatica es NBC 827", celular="3190000007"),
        simple("Jaime Echeverri Duque", "jaime.echeverri", [e(U, "Ingeniería Electrónica", inst="Universidad Pontificia Bolivariana")],
               "Ingeniero de Mantenimiento", 5, "mantenimiento",
               "NO CUMPLE titulo: Electronica (NBC 829) no es afin a 831/828; aviso de SOBRECALIFICADO",
               celular="3190000008"),
        simple("Lorena Patino Sierra", "lorena.patino", [e(U, "Ingeniería Ambiental", inst="Universidad de Medellin")],
               "Ingeniera Ambiental", 4, "ambiental", "CUMPLE: titulo exacto", celular="3190000009"),
        simple("Felipe Arango Londono", "felipe.arango", [e(U, "Ingeniería Industrial", inst="Universidad EAFIT")],
               "Ingeniero de Procesos", 4, "ambiental", "NO CUMPLE: Ing. Industrial (NBC 830) no es afin a 820/934",
               celular="3190000010"),
        simple("Marcela Ochoa Villa", "marcela.ochoa", [e(U, "Ingeniería Sanitaria")], "Ingeniera Sanitaria", 4,
               "2026-PRUEBA-01", "CUMPLE por AFIN: Sanitaria es NBC 820", celular="3190000011"),
        simple("Daniel Vasquez Montoya", "daniel.vasquez", [e(TGO, "Tecnología en Gestión Ambiental", inst="SENA")],
               "Tecnologo Ambiental", 4, "2026-PRUEBA-01",
               "NO CUMPLE NIVEL: Tecnologo (pide Universitario), aunque el titulo Gestion ambiental es exacto",
               celular="3190000012"),
        simple("Wilmar Rendon Castro", "wilmar.rendon", [e(TEC, "Técnico en Operación de Plantas de Tratamiento", inst="SENA")],
               "Operador de Planta", 3, "2026-PRUEBA-02", "CUMPLE: titulo exacto (Operacion de plantas)",
               celular="3190000013"),
        simple("Edwin Mora Quintero", "edwin.mora", [e(TGO, "Tecnología en Electricidad", inst="Instituto Tecnologico Metropolitano")],
               "Electricista", 3, "2026-PRUEBA-02", "NO CUMPLE titulo: Electricidad (NBC 828) no es afin a 830/820",
               celular="3190000014"),
        simple("Sandra Milena Cano Ruiz", "sandra.cano", [e(U, "Ingeniería Industrial", inst="Universidad Nacional de Colombia")],
               "Supervisora de Planta", 3, "2026-PRUEBA-02",
               "CUMPLE por AFIN (Industrial, NBC 830) y SOBRECALIFICADA (Universitario vs Tecnico)",
               celular="3190000015"),
        simple("Gustavo Lopera Mejia", "gustavo.lopera",
               [e(U, "Ingeniería Civil"), e(POS, "Especialización en Vías y Transporte", "2016-01", "2016-12")],
               "Ingeniero de Proyectos", 7, "2026-PRUEBA-03", "CUMPLE: Postgrado + titulo exacto Ing. Civil",
               extra=[idioma("Ingles", "Intermedio", "EF Education First", "2017-01")], celular="3190000016"),
        simple("Liliana Correa Zapata", "liliana.correa", [e(U, "Ingeniería Civil")], "Ingeniera Residente", 7,
               "2026-PRUEBA-03", "NO CUMPLE NIVEL: Universitario (pide Postgrado), titulo exacto",
               extra=[idioma("Ingles", "Avanzado", "EF Education First", "2017-01")], celular="3190000017"),
        simple("Jorge Mario Arias Gil", "jorge.arias",
               [e(U, "Arquitectura", inst="Universidad Pontificia Bolivariana"),
                e(POS, "Maestría en Construcción", "2016-01", "2017-12", inst="Universidad Nacional de Colombia")],
               "Director de Obra", 8, "2026-PRUEBA-03",
               "CUMPLE por AFIN gracias a la MAESTRIA (Construccion, NBC 825); Arquitectura (818) sola no seria afin",
               extra=[idioma("Ingles", "Intermedio", "EF Education First", "2017-01")], celular="3190000018"),
        simple("Alejandra Rios Cardona", "alejandra.rios", [e(U, "Derecho", inst="Universidad de Medellin")],
               "Abogada", 4, "2026-P02-01", "CUMPLE: titulo exacto", celular="3190000019"),
        simple("Tatiana Gil Pulgarin", "tatiana.gil", [e(U, "Ciencias Políticas")], "Asesora de Contratacion", 4,
               "2026-P02-01", "NO CUMPLE: Ciencias Politicas no es Derecho y la vacante NO acepta afines",
               celular="3190000020"),
        simple("Monica Salazar Jaramillo", "monica.salazar", [e(U, "Administración en Salud Ocupacional")],
               "Profesional SST", 5, "2026-P02-03", "CUMPLE: titulo exacto (Salud ocupacional)",
               extra=[certificacion("Curso 50 horas SG-SST", "SST-1021", "2020-01", "ARL Sura")], celular="3190000021"),
        simple("Federico Mesa Ospina", "federico.mesa",
               [e(U, "Ingeniería Sanitaria"), e(POS, "Maestría en Recursos Hidráulicos", "2016-01", "2017-12")],
               "Ingeniero de Proyectos Hidraulicos", 8, "2026-P02-05", "CUMPLE: Postgrado + titulo exacto (Sanitaria)",
               extra=[idioma("Ingles", "Avanzado", "EF Education First", "2018-01")], celular="3190000022"),
        # Graduado de una carrera y con la pedida a medias: no debe sumar el nivel
        # de una y el titulo de la otra.
        simple("Esteban Cardenas Lopez", "esteban.cardenas",
               [e(U, "Ingeniería Ambiental", inst="Universidad de Medellin"),
                e(U, "Ingeniería de Sistemas", "2018-01", "2021-06", graduado="no", inst="Universidad EAFIT")],
               "Analista de Sistemas", 4, "sistemas",
               "NO CUMPLE: graduado de Ing. Ambiental, pero Ing. de Sistemas (la pedida) esta sin graduar",
               extra=[idioma("Ingles", "Intermedio", "EAFIT Idiomas", "2019-01")], celular="3190000023"),
    ]

    print(f"\n=== 3. Creando {len(candidatos)} candidatos y postulandolos ===")
    print("    (tarda varios minutos por los limites de registro y login por minuto)\n")
    resumen = []
    for i, (nombre, correo_base, registros, experiencia, conflicto, datos, postulaciones) in enumerate(candidatos, 1):
        correo = f"{correo_base}.prueba{lote}@example.com"
        cedula = f"10{lote:02d}{800000 + i}"
        # Si el candidato ya existe (script corrido antes) y ya esta postulado, no se repite.
        token = login(correo, CLAVE_CANDIDATOS)
        if token:
            st, mias = _req("GET", f"{CANDIDATOS}/api/v1/solicitudes/mias", token=token)
            if st == 200 and mias:
                s = mias[0]
                print(f"  =  {nombre} ya estaba postulado ({s.get('radicado')})")
                resumen.append((nombre, correo, postulaciones[0][0], s.get("radicado"), postulaciones[0][1]))
                continue
        else:
            token = v2.registrar_y_login(nombre, correo, CLAVE_CANDIDATOS)
        if not token:
            print(f"  ⚠️  No se pudo registrar/iniciar sesion con {nombre}.")
            continue
        profesion = next((r["titulo"] for r in registros if r.get("tipo") == "estudio"), "")
        if not completar_perfil(token, nombre, cedula, correo, registros, experiencia, conflicto, profesion,
                                f"TP-{cedula[-6:]}", datos):
            continue
        for clave, esperado in postulaciones:
            vid = V.get(clave)
            if not vid:
                print(f"  {nombre}: la vacante {clave} no existe, se omite")
                continue
            radicado, error = inscribirme(token, vid)
            print(f"  {'OK' if radicado else '⚠️ '} {nombre} -> {clave}" + (f" ({radicado})" if radicado else f": {error}"))
            resumen.append((nombre, correo, clave, radicado or "-", esperado))

    print("\n=== Listo ===")
    print(f"Clave de todos los candidatos: {CLAVE_CANDIDATOS}\n")
    print(f"{'Candidato':<32} {'Vacante':<16} {'Radicado':<16} Resultado esperado en estudios")
    print("-" * 140)
    for nombre, _, clave, radicado, esperado in resumen:
        print(f"{nombre:<32} {clave:<16} {radicado:<16} {esperado}")


if __name__ == "__main__":
    main()
