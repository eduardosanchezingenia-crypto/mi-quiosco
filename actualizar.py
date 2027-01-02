"""Mi Quiosco · recopilador de fuentes.

Lee fuentes.toml, descarga los feeds, filtra por fechas, comprueba el muro de
pago de los artículos de prensa y guarda el resultado en datos/contenido.json.

Uso directo (lo usa la tarea programada diaria):
    python actualizar.py               → últimos N días (dias_visibles), a mano
    python actualizar.py --automatica  → lo mismo, marcado como actualización diaria
"""
from __future__ import annotations

import html
import json
import re
import socket
import sys
import threading
import time
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "fuentes.toml"
DATOS = BASE / "datos"
CONTENIDO = DATOS / "contenido.json"
# Versión compartida (la que ven otras personas): incluye además las fuentes solo_compartida.
CONTENIDO_COMPARTIDA = DATOS / "compartida.json"
VEREDICTOS = DATOS / "paywall_cache.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CABECERAS = {"User-Agent": UA, "Accept-Language": "es-ES,es;q=0.9",
             "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
    "media": "http://search.yahoo.com/mrss/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
TZ_LOCAL = datetime.now().astimezone().tzinfo

_bloqueo_veredictos = threading.Lock()


# ───────────────────────────── utilidades ──────────────────────────────────
def cargar_config() -> dict:
    with open(CONFIG, "rb") as f:
        return tomllib.load(f)


# Como mucho 2 descargas a la vez de una misma web: con más, algunos periódicos (p. ej. EL PAÍS)
# toman la ráfaga por un robot y responden 403, sobre todo desde servidores como los de GitHub.
_por_web: dict[str, threading.BoundedSemaphore] = {}
_bloqueo_webs = threading.Lock()


def _turno(url: str) -> threading.BoundedSemaphore:
    web = (urllib.parse.urlsplit(url).hostname or "").lower()
    with _bloqueo_webs:
        return _por_web.setdefault(web, threading.BoundedSemaphore(2))


def descargar(url: str, limite: int = 3_000_000, timeout: int = 20, intentos: int = 2) -> bytes:
    req = urllib.request.Request(url, headers=CABECERAS)
    with _turno(url):
        for i in range(intentos):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return r.read(limite)
            except urllib.error.HTTPError as e:
                # Bloqueo por ráfaga, «demasiadas peticiones» o fallo temporal: pausa y otro intento.
                if e.code in (403, 429, 500, 502, 503, 504) and i < intentos - 1:
                    time.sleep(3 + 4 * i)
                    continue
                raise  # 404… no mejora reintentando
            except Exception:  # noqa: BLE001 — cortes de red puntuales
                if i == intentos - 1:
                    raise
    raise RuntimeError("inalcanzable")


def normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9 ]+", " ", t)


def limpiar_html(texto: str, maximo: int = 240) -> str:
    t = re.sub(r"<[^>]+>", " ", html.unescape(texto or ""))
    t = re.sub(r"\s+", " ", html.unescape(t)).strip()
    if t.lower() in ("null", "none", "undefined"):
        return ""
    return t if len(t) <= maximo else t[: maximo - 1].rsplit(" ", 1)[0] + "…"


def parsear_fecha(texto: str | None) -> datetime | None:
    if not texto:
        return None
    texto = texto.strip()
    try:
        d = parsedate_to_datetime(texto)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=TZ_LOCAL)
    return d


def parsear_duracion(texto: str | None) -> int | None:
    """Devuelve segundos a partir de '01:02:03', '62:03' o '3723'."""
    if not texto:
        return None
    texto = texto.strip()
    try:
        if ":" in texto:
            seg = 0
            for parte in texto.split(":"):
                seg = seg * 60 + int(float(parte))
            return seg
        return int(float(texto))
    except ValueError:
        return None


def formatear_duracion(seg: int | None) -> str:
    if not seg or seg < 5:
        return ""
    h, m = divmod(round(seg / 60), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def dominio(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


# ───────────────────────────── lectura de feeds ────────────────────────────
def _texto(nodo, *rutas) -> str:
    for ruta in rutas:
        v = nodo.findtext(ruta, namespaces=NS)
        if v and v.strip():
            return v.strip()
    return ""


def leer_feed(url: str) -> list[dict]:
    crudo = descargar(url, limite=40_000_000, timeout=40)  # algunos podcasts tienen feeds de >10 MB
    crudo = crudo.lstrip(b"\xef\xbb\xbf \r\n\t")
    try:
        raiz = ET.fromstring(crudo)
    except ET.ParseError:
        # Algunos feeds traen caracteres de control no válidos en XML.
        limpio = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", crudo)
        raiz = ET.fromstring(limpio)

    entradas = []
    # Portada del podcast/medio: se usa cuando el episodio no trae imagen propia.
    imagen_canal = ""
    canal = raiz.find("channel")
    if canal is not None:
        n = canal.find("itunes:image", NS)
        imagen_canal = (n.get("href", "") if n is not None else "") or (canal.findtext("image/url") or "").strip()
    items = raiz.findall(".//item")
    es_atom = not items
    if es_atom:
        items = raiz.findall("atom:entry", NS) or raiz.findall(".//atom:entry", NS)

    for it in items:
        if es_atom:
            titulo = _texto(it, "atom:title")
            enlace = ""
            for l in it.findall("atom:link", NS):
                if l.get("rel", "alternate") == "alternate":
                    enlace = l.get("href", "")
                    break
            fecha = _texto(it, "atom:published", "atom:updated")
            resumen = _texto(it, "media:group/media:description", "atom:summary", "atom:content")
            autor = _texto(it, "atom:author/atom:name")
            mini = it.find("media:group/media:thumbnail", NS)
            imagen = mini.get("url") if mini is not None else ""
            audio, duracion = "", None
        else:
            titulo = _texto(it, "title")
            enlace = _texto(it, "link")
            guid = it.find("guid")
            if not enlace.startswith("http") and guid is not None and (guid.text or "").startswith("http"):
                enlace = guid.text.strip()
            enc = it.find("enclosure")
            audio = ""
            if enc is not None and (enc.get("type", "").startswith("audio") or enc.get("url", "").split("?")[0].endswith((".mp3", ".m4a"))):
                audio = enc.get("url", "")
            if not enlace.startswith("http"):
                enlace = audio or (enc.get("url", "") if enc is not None else "")
            fecha = _texto(it, "pubDate", "dc:date", "atom:published")
            resumen = _texto(it, "description", "itunes:summary", "content:encoded")
            autor = _texto(it, "dc:creator", "author", "itunes:author")
            duracion = parsear_duracion(_texto(it, "itunes:duration"))
            imagen = ""
            for ruta in ("media:thumbnail", "media:content", "itunes:image"):
                n = it.find(ruta, NS)
                if n is not None and (n.get("url") or n.get("href")):
                    if ruta == "media:content" and not (n.get("medium") == "image" or n.get("type", "").startswith("image")
                                                        or re.search(r"\.(jpe?g|png|webp|gif)(\?|$)", n.get("url", ""), re.I)):
                        continue  # media:content también se usa para el propio audio/vídeo
                    imagen = n.get("url") or n.get("href")
                    break

        entradas.append({
            "titulo": limpiar_html(titulo, 300),
            "url": enlace.strip(),
            "fecha": parsear_fecha(fecha),
            "resumen": limpiar_html(resumen),
            "autor": limpiar_html(autor, 120),
            "audio": audio,
            "duracion_s": duracion,
            "imagen": imagen or (imagen_canal if audio else ""),
        })
    return entradas


def buscar_noticias(consulta: str) -> list[dict]:
    """Bing Noticias en RSS: devuelve enlaces directos a los artículos."""
    url = "https://www.bing.com/news/search?" + urllib.parse.urlencode(
        {"q": consulta, "format": "rss", "setlang": "es", "cc": "ES", "qft": 'sortbydate="1"'})
    resultados = []
    for e in leer_feed(url):
        real = urllib.parse.parse_qs(urllib.parse.urlparse(e["url"]).query).get("url", [e["url"]])[0]
        e["url"] = real
        resultados.append(e)
    return resultados


# ───────────────────────────── muro de pago ────────────────────────────────
_RE_LIBRE = re.compile(r'"isAccessibleForFree"\s*:\s*"?(true|false)', re.I)
_RE_AUTORES = [
    re.compile(r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+property=["\']article:author["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+name=["\']parsely-author["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'"author"\s*:\s*\[?\s*\{[^{}]*?"name"\s*:\s*"([^"]+)"', re.I),
    re.compile(r'<meta[^>]+name=["\']cXenseParse:author["\'][^>]+content=["\']([^"\']+)', re.I),
]
_RE_IMAGEN = [
    re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', re.I),
    re.compile(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)', re.I),
]


def _cargar_veredictos() -> dict:
    try:
        return json.loads(VEREDICTOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def analizar_pagina(url: str, marcadores: list[str], cache: dict) -> dict:
    """¿Se puede leer gratis? Devuelve {'libre': bool, 'motivo': str, 'autores': [...]}."""
    with _bloqueo_veredictos:
        previo = cache.get(url)
    if previo and previo.get("libre") is not None and "imagen" in previo:
        return previo

    resultado = {"libre": False, "motivo": "", "autores": [], "imagen": "",
                 "visto": datetime.now().isoformat(timespec="seconds")}
    try:
        pagina = descargar(url, limite=2_000_000, timeout=20).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        resultado["motivo"] = f"no se puede abrir (HTTP {e.code})"
        resultado["libre"] = None  # no se guarda en caché: puede ser un fallo puntual
        return resultado
    except Exception as e:  # noqa: BLE001
        resultado["motivo"] = f"no se puede abrir ({type(e).__name__})"
        resultado["libre"] = None
        return resultado

    autores = []
    for patron in _RE_AUTORES:
        autores += [html.unescape(a).strip() for a in patron.findall(pagina)]
    resultado["autores"] = list(dict.fromkeys(a for a in autores if a and not a.startswith("http")))[:6]
    for patron in _RE_IMAGEN:
        m = patron.search(pagina)
        if m and m.group(1).startswith("http"):
            resultado["imagen"] = html.unescape(m.group(1))
            break

    marcas = [m.lower() for m in _RE_LIBRE.findall(pagina)]
    bajo = pagina.lower()
    if "false" in marcas:
        resultado["motivo"] = "el periódico lo marca como contenido de pago"
    elif any(m.lower() in bajo for m in marcadores):
        resultado["motivo"] = "la página muestra un aviso de suscripción"
    else:
        resultado["libre"] = True
        resultado["motivo"] = "abierto"

    with _bloqueo_veredictos:
        cache[url] = resultado
    return resultado


def es_de_autor(nombre: str, alias: list[str], autores: list[str]) -> bool:
    candidatos = [nombre, *alias]
    texto_autores = [set(normalizar(a).split()) for a in autores]
    for c in candidatos:
        fichas = [t for t in normalizar(c).split() if len(t) > 1]
        if fichas and any(all(t in a for t in fichas) for a in texto_autores):
            return True
    return False


# ───────────────────────────── proceso por fuente ──────────────────────────
def procesar_fuente(f: dict, ajustes: dict, desde: datetime, hasta: datetime, cache: dict) -> dict:
    tipo = f.get("tipo", "rss")
    seccion = f.get("seccion", "prensa")
    salida = {
        "nombre": f["nombre"],
        "tipo": tipo,
        "web": f.get("web") or "",
        "items": [],
        "descartados_pago": 0,
        "error": None,
    }
    # Nombre de la persona para comprobar la firma: campo «persona» o el nombre
    # de la tarjeta sin lo que va tras «·», «(» o ««».
    persona = f.get("persona") or re.split(r"[·(«]", f["nombre"])[0].strip()
    max_items = int(f.get("max_por_fuente", ajustes.get("max_por_fuente", 12)))
    excluir_dom = [d.lower() for d in ajustes.get("excluir_dominios", [])]
    marcadores = ajustes.get("marcadores_paywall", [])
    comprobar = f.get("comprobar_paywall", seccion == "prensa")
    filtro = re.compile(f["filtro"], re.I) if f.get("filtro") else None
    excluir = re.compile(f["excluir"], re.I) if f.get("excluir") else None
    dur_max = f.get("duracion_max_min")
    dur_min = f.get("duracion_min_min")

    try:
        # 1) Recoger candidatos
        candidatos: list[dict] = []
        if tipo == "youtube":
            canal = f.get("canal", "")
            url = f.get("url") or f"https://www.youtube.com/feeds/videos.xml?channel_id={canal}"
            if not salida["web"]:
                salida["web"] = f"https://www.youtube.com/channel/{canal}"
            candidatos = leer_feed(url)
            if ajustes.get("excluir_shorts", True):
                candidatos = [c for c in candidatos if "/shorts/" not in c["url"]]
        elif tipo == "autor":
            consultas = f.get("buscar") or [f'"{persona}"']
            if not salida["web"]:
                salida["web"] = "https://www.bing.com/news/search?" + urllib.parse.urlencode({"q": consultas[0]})
            vistos = set()
            for q in consultas:
                sitio = re.search(r"site:(\S+)", q)
                try:
                    for c in buscar_noticias(q):
                        # El buscador a veces ignora «site:»; lo reforzamos aquí.
                        if sitio and not dominio(c["url"]).endswith(sitio.group(1).lower().removeprefix("www.")):
                            continue
                        if c["url"] not in vistos:
                            vistos.add(c["url"]); c["_verificar_autor"] = True; candidatos.append(c)
                except Exception:  # noqa: BLE001 — una búsqueda fallida no tumba la fuente
                    pass
            for fu in f.get("feeds", []):
                try:
                    for c in leer_feed(fu):
                        if c["url"] not in vistos and es_de_autor(persona, f.get("alias", []), [c["autor"]]):
                            vistos.add(c["url"]); candidatos.append(c)
                except Exception:  # noqa: BLE001
                    pass
        else:  # podcast / rss
            candidatos = leer_feed(f["url"])
            if f.get("autor_feed"):
                candidatos = [c for c in candidatos if es_de_autor(f["autor_feed"], [], [c["autor"]])]

        # 2) Filtros baratos (fecha, texto, duración, dominio)
        elegidos = []
        for c in candidatos:
            if not c["url"].startswith("http") or not c["titulo"]:
                continue
            if c["fecha"] is None or not (desde <= c["fecha"] < hasta):
                continue
            if any(dominio(c["url"]).endswith(d) for d in excluir_dom):
                continue
            texto = f'{c["titulo"]} {c["resumen"]}'
            if filtro and not filtro.search(texto):
                continue
            if excluir and excluir.search(texto):
                continue
            d = c["duracion_s"]
            if dur_max and d and d > dur_max * 60:
                continue
            if dur_min and d and d < dur_min * 60:
                continue
            elegidos.append(c)
        elegidos.sort(key=lambda c: c["fecha"], reverse=True)

        # 3) Muro de pago y autoría (solo prensa)
        if comprobar or tipo == "autor":
            # Con autores se miran más candidatos: muchos resultados son entrevistas o noticias sobre ellos.
            revisar = elegidos[: 60 if tipo == "autor" else max_items * 2]
            with ThreadPoolExecutor(max_workers=6) as pool:
                analisis = list(pool.map(lambda c: analizar_pagina(c["url"], marcadores, cache), revisar))
            titulos_vistos = set()
            finales = []
            for c, a in zip(revisar, analisis):
                if c.get("_verificar_autor") and not es_de_autor(persona, f.get("alias", []), a["autores"]):
                    continue  # habla de la persona, pero no lo firma ella
                clave = normalizar(re.sub(r"^opini[oó]n\s*\|\s*|, por [A-ZÁÉÍÓÚ].*$", "", c["titulo"])).strip()
                if comprobar and not a["libre"]:
                    salida["descartados_pago"] += 1
                    motivos = salida.setdefault("motivos_descarte", {})
                    motivos[a["motivo"]] = motivos.get(a["motivo"], 0) + 1
                    continue
                if clave in titulos_vistos:
                    continue  # misma columna publicada en otro periódico
                titulos_vistos.add(clave)
                if not c["imagen"]:
                    c["imagen"] = a.get("imagen", "")
                finales.append(c)
            elegidos = finales

        # 4) Imagen de portada para las entradas que no traen (p. ej. vídeos de RTVE)
        sin_imagen = [c for c in elegidos[:max_items] if not c["imagen"] and c["url"] != c["audio"]]
        if sin_imagen:
            with ThreadPoolExecutor(max_workers=6) as pool:
                for c, a in zip(sin_imagen, pool.map(lambda c: analizar_pagina(c["url"], marcadores, cache), sin_imagen)):
                    c["imagen"] = a.get("imagen", "")

        for c in elegidos[:max_items]:
            salida["items"].append({
                "titulo": c["titulo"],
                "url": c["url"],
                "fecha": c["fecha"].astimezone(TZ_LOCAL).isoformat(timespec="minutes"),
                "resumen": c["resumen"],
                "audio": c["audio"],
                "duracion": formatear_duracion(c["duracion_s"]),
                "duracion_s": c["duracion_s"] or 0,
                "imagen": c["imagen"],
                "medio": dominio(c["url"]) if seccion == "prensa" else "",
            })
    except Exception as e:  # noqa: BLE001
        salida["error"] = f"No se pudo leer la fuente ({type(e).__name__}: {str(e)[:120]})"
    return salida


# ───────────────────────────── ventana de fechas ───────────────────────────
def ventana(ajustes: dict) -> tuple[datetime, datetime]:
    """Ventana móvil: siempre los últimos N días, así lo que supera N días desaparece."""
    ahora = datetime.now(TZ_LOCAL)
    return ahora - timedelta(days=dias_visibles(ajustes)), ahora + timedelta(minutes=5)


def dias_visibles(ajustes: dict) -> int:
    return int(ajustes.get("dias_visibles", ajustes.get("dias_manual", 7)))


def ultimo_hito(ajustes: dict) -> datetime:
    """Fecha y hora de la última actualización diaria que «tocaba» (hoy a la hora fijada,
    o ayer si hoy aún no ha llegado)."""
    h, m = (int(x) for x in ajustes.get("hora_automatica", "07:00").split(":"))
    ahora = datetime.now(TZ_LOCAL)
    hito = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    return hito - timedelta(days=1) if hito > ahora else hito


def toca_automatica(ruta: Path | None = None) -> bool:
    """¿Falta la actualización de hoy? También si el PC estaba apagado o dormido a esa hora."""
    ruta = ruta or CONTENIDO
    try:
        ajustes = cargar_config().get("ajustes", {})
        datos = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
        ultima = datos.get("actualizado")
        return not ultima or datetime.fromisoformat(ultima) < ultimo_hito(ajustes)
    except Exception:  # noqa: BLE001 — ante la duda, actualizar
        return True


def esperar_red(intentos: int = 10, pausa: int = 30) -> bool:
    """Al despertar el PC la red tarda un poco: espera hasta ~5 minutos a que haya conexión."""
    for i in range(intentos):
        try:
            socket.create_connection(("api.rtve.es", 443), timeout=8).close()
            return True
        except OSError:
            if i < intentos - 1:
                time.sleep(pausa)
    return False


# ───────────────────────────── acumulación ─────────────────────────────────
def firma(f: dict, ajustes: dict) -> str:
    """Huella de la configuración de una fuente: si cambia, no se reutiliza lo anterior."""
    claves = {k: v for k, v in f.items() if k not in ("nombre", "grupo", "web", "activa", "solo_compartida")}
    claves["_global"] = [ajustes.get("max_por_fuente"), ajustes.get("excluir_dominios"),
                         ajustes.get("marcadores_paywall"), ajustes.get("excluir_shorts")]
    return json.dumps(claves, sort_keys=True, ensure_ascii=False)


def fusionar(nuevos: list[dict], previos: list[dict], desde: datetime, maximo: int) -> list[dict]:
    """Suma a lo recién leído lo que ya se tenía y sigue dentro de la ventana.

    Muchos feeds solo guardan las últimas 10-20 entradas: sin esto, una pieza de
    hace tres días desaparecería aunque aún le quedasen cuatro en la página.
    """
    por_url = {}
    for i in previos:
        try:
            if datetime.fromisoformat(i["fecha"]) >= desde:
                por_url[i["url"]] = i
        except (KeyError, TypeError, ValueError):
            continue
    por_url.update({i["url"]: i for i in nuevos})  # lo nuevo manda (títulos o imágenes corregidos)
    return sorted(por_url.values(), key=lambda i: datetime.fromisoformat(i["fecha"]), reverse=True)[:maximo]


# ───────────────────────────── actualización completa ──────────────────────
def actualizar(automatica: bool = False, progreso=None, compartida: bool = False) -> dict:
    """Recorre todas las fuentes y guarda datos/contenido.json.

    Con compartida=True incluye también las fuentes «solo_compartida» y guarda en
    datos/compartida.json (la versión que se publica para otras personas)."""
    cfg = cargar_config()
    ajustes = cfg.get("ajustes", {})
    nombres_seccion = cfg.get("secciones", {"audio": "Escuchar y ver", "prensa": "Leer"})
    fuentes = [f for f in cfg.get("fuente", [])
               if f.get("activa", True) and (compartida or not f.get("solo_compartida", False))]
    desde, hasta = ventana(ajustes)
    salida = CONTENIDO_COMPARTIDA if compartida else CONTENIDO

    anterior = {}
    if salida.exists():
        try:
            anterior = json.loads(salida.read_text(encoding="utf-8"))
        except ValueError:
            pass
    previas = {f["nombre"]: f for s in anterior.get("secciones", []) for g in s.get("grupos", [])
               for f in g.get("fuentes", [])}

    DATOS.mkdir(exist_ok=True)
    cache = _cargar_veredictos()
    # Olvidar veredictos de más de 30 días
    limite = (datetime.now() - timedelta(days=30)).isoformat()
    cache = {u: v for u, v in cache.items() if v.get("visto", "") >= limite}

    hechas = 0
    lock = threading.Lock()

    recien_traidas: list[int] = []

    def tarea(f):
        nonlocal hechas
        r = procesar_fuente(f, ajustes, desde, hasta, cache)
        with lock:
            recien_traidas.append(len(r["items"]))  # antes de sumar lo de otros días
        r["firma"] = firma(f, ajustes)
        previa = previas.get(f["nombre"])
        if previa and previa.get("firma") == r["firma"]:
            maximo = int(f.get("max_por_fuente", ajustes.get("max_por_fuente", 12)))
            r["items"] = fusionar(r["items"], previa.get("items", []), desde, maximo)
        with lock:
            hechas += 1
            if progreso:
                progreso(hechas, len(fuentes), f["nombre"])
        return r

    if progreso:
        progreso(0, len(fuentes), "")
    with ThreadPoolExecutor(max_workers=8) as pool:
        resultados = list(pool.map(tarea, fuentes))

    # Sin conexión ninguna fuente trae nada nuevo (con decenas de fuentes y 7 días, con red
    # eso no pasa): no se guarda, para no dar por hecha la actualización del día.
    if fuentes and sum(recien_traidas) == 0:
        raise RuntimeError("ninguna fuente trajo nada (¿sin conexión?); no se guarda nada")

    secciones = []
    for clave, titulo in nombres_seccion.items():
        grupos: dict[str, list] = {}
        for f, r in zip(fuentes, resultados):
            if f.get("seccion", "prensa") == clave:
                grupos.setdefault(f.get("grupo", "Otros"), []).append(r)
        if grupos:  # una sección sin fuentes (p. ej. solo de la versión compartida) no se muestra
            secciones.append({"id": clave, "titulo": titulo,
                              "grupos": [{"titulo": g, "fuentes": fs} for g, fs in grupos.items()]})

    ahora = datetime.now(TZ_LOCAL).isoformat(timespec="seconds")
    datos = {
        "actualizado": ahora,
        "modo": "automática" if automatica else "manual",
        "dias_visibles": dias_visibles(ajustes),
        "desde": desde.isoformat(timespec="minutes"),
        "hasta": min(hasta, datetime.now(TZ_LOCAL)).isoformat(timespec="minutes"),
        "ultima_automatica": ahora if automatica else anterior.get("ultima_automatica"),
        "compartida": compartida,
        "secciones": secciones,
    }
    _guardar(salida, datos)
    _guardar(VEREDICTOS, cache)
    return datos


def _guardar(ruta: Path, datos) -> None:
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    auto = "--automatica" in sys.argv
    comp = "--compartida" in sys.argv
    # --si-toca: lo usa la tarea de Windows, que también salta al encender, iniciar sesión o
    # desbloquear el PC; solo actualiza si aún falta la actualización de hoy.
    if "--si-toca" in sys.argv:
        if not toca_automatica(CONTENIDO_COMPARTIDA if comp else CONTENIDO):
            print("Ya está al día.")
            sys.exit(0)
        if not esperar_red():
            print("Sin conexión: se intentará la próxima vez.")
            sys.exit(0)
    d = actualizar(auto, lambda h, t, n: print(f"[{h}/{t}] {n}") if n else None, compartida=comp)
    total = sum(len(f["items"]) for s in d["secciones"] for g in s["grupos"] for f in g["fuentes"])
    print(f"Listo: {total} entradas guardadas en {CONTENIDO_COMPARTIDA if comp else CONTENIDO}")
    if auto and not comp:
        # En tu ordenador, tras la actualización diaria: lleva tus cambios a la versión compartida
        # y pide a GitHub que la actualice ya (su tarea programada llega con horas de retraso).
        from publicar import lanzar_compartida, publicar
        resultado = publicar()
        print("Versión compartida:", resultado)
        if resultado != "publicado":  # al subir cambios GitHub ya se pone en marcha solo
            print("Versión compartida:", lanzar_compartida())
