"use strict";

const VISIBLES = 5;
const DIA_MS = 86400000;
const VELOCIDADES = [1, 1.25, 1.5, 1.75, 2];
// Estático = versión publicada (sin servidor): lee un datos.json que GitHub regenera cada mañana.
const MODO = window.QUIOSCO || { estatico: false };
// http://localhost:8765/?compartida → vista previa de lo que ve quien recibe el enlace.
const URL_DATOS = MODO.estatico ? MODO.datos
  : new URLSearchParams(location.search).has("compartida") ? "/api/datos?compartida=1" : "/api/datos";
const $ =(s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

let datos = null;
let vista = localStorage.getItem("vista") || "feed";          // feed | fuentes
let seccionActiva = localStorage.getItem("seccion") || "todo"; // todo | audio | prensa
let grupoActivo = "todo";
let soloNuevas = false;
const abiertas = new Set();
const colores = new Map(); // grupo → variable de color

const fmtDia = new Intl.DateTimeFormat("es-ES", { weekday: "short", day: "numeric", month: "short" });
const fmtCabDia = new Intl.DateTimeFormat("es-ES", { weekday: "long" });
const fmtCabFecha = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "long" });
const fmtHoraCorta = new Intl.DateTimeFormat("es-ES", { hour: "2-digit", minute: "2-digit" });
const fmtCompleta = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
const fmtHoy = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

const SVG = {
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.5l13 7.5-13 7.5z" fill="currentColor"/></svg>',
  pausa: '<svg viewBox="0 0 24 24"><path d="M6 4h4v16H6zM14 4h4v16h-4z" fill="currentColor"/></svg>',
  podcast: '<svg viewBox="0 0 24 24"><path d="M12 3a4 4 0 0 0-4 4v5a4 4 0 0 0 8 0V7a4 4 0 0 0-4-4zM5 11a7 7 0 0 0 14 0M12 18v3" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  video: '<svg viewBox="0 0 24 24"><rect x="2.5" y="5" width="19" height="14" rx="3" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M10 9l5 3-5 3z" fill="currentColor"/></svg>',
  articulo: '<svg viewBox="0 0 24 24"><path d="M5 4h11l3 3v13H5zM8 10h8M8 14h8M8 18h5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
};
const NOMBRE_TIPO = { podcast: "Audio", video: "Vídeo", articulo: "Artículo" };

function el(tag, attrs = {}, ...hijos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "html") n.innerHTML = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const h of hijos.flat()) if (h != null) n.append(h.nodeType ? h : document.createTextNode(h));
  return n;
}

const sinTildes = (t) => (t || "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
const mayus = (t) => t.charAt(0).toUpperCase() + t.slice(1);

// ───────────────────────── memoria local ─────────────────────────
// Lo abierto, lo que había en la visita anterior y por dónde ibas en cada audio.
const memoria = {
  leer(clave, def) { try { return JSON.parse(localStorage.getItem(clave)) ?? def; } catch { return def; } },
  guardar(clave, v) { try { localStorage.setItem(clave, JSON.stringify(v)); } catch { /* lleno o bloqueado */ } },
};
const vistos = new Set(memoria.leer("vistos", []));
const posiciones = memoria.leer("posiciones", {});
const previas = memoria.leer("conocidas", null);
const conocidas = previas ? new Set(previas) : null; // null = primera visita: nada se marca como nuevo

function todasLasUrls() {
  const u = [];
  if (datos) for (const s of datos.secciones) for (const g of s.grupos) for (const f of g.fuentes) for (const i of f.items) u.push(i.url);
  return u;
}

function guardarVisita() {
  if (!datos) return;
  const actuales = todasLasUrls();
  memoria.guardar("conocidas", actuales);
  const vivas = new Set(actuales);
  memoria.guardar("vistos", [...vistos].filter((u) => vivas.has(u)));
}

function marcarVisto(url) {
  if (!url || vistos.has(url)) return;
  vistos.add(url);
  memoria.guardar("vistos", [...vistos].slice(-1500));
  $$(`[data-url="${CSS.escape(url)}"]`).forEach((n) => { n.classList.add("visto"); n.classList.remove("nuevo"); n.querySelector(".nuevo-sello")?.remove(); });
}

const esNueva = (url) => !!conocidas && !conocidas.has(url) && !vistos.has(url);

// ───────────────────────── datos ─────────────────────────
async function cargar() {
  datos = await (await fetch(URL_DATOS, { cache: "no-cache" })).json();
  // Lo que supera los días visibles deja de mostrarse aunque no haya habido actualización.
  const limite = Date.now() - (datos.dias_visibles || 7) * DIA_MS;
  for (const s of datos.secciones) for (const g of s.grupos) for (const f of g.fuentes)
    f.items = f.items.filter((i) => new Date(i.fecha).getTime() >= limite);
  colores.clear();
  let n = 0;
  for (const s of datos.secciones) for (const g of s.grupos) if (!colores.has(g.titulo)) colores.set(g.titulo, `var(--g${n++ % 7})`);
  pintarTodo();
}

function tipoDe(i, seccion) {
  if (i.audio) return "podcast";
  if (/youtube\.com|youtu\.be|\/play\/videos\//.test(i.url)) return "video";
  return seccion === "prensa" ? "articulo" : "video";
}

function seccionesVisibles() {
  return datos.secciones.filter((s) => seccionActiva === "todo" || s.id === seccionActiva);
}

function busqueda() { return sinTildes($("#buscador").value.trim()); }
const coincide = (i, f, q) => !q || sinTildes(`${i.titulo} ${i.resumen} ${f.nombre}`).includes(q);

function entradasPlanas() {
  const q = busqueda();
  const out = [];
  for (const s of seccionesVisibles()) for (const g of s.grupos) {
    if (grupoActivo !== "todo" && g.titulo !== grupoActivo) continue;
    for (const f of g.fuentes) for (const i of f.items) {
      if (!coincide(i, f, q)) continue;
      if (soloNuevas && !esNueva(i.url)) continue;
      out.push({ ...i, fuente: f.nombre, web: f.web, grupo: g.titulo, seccion: s.id, tipo: tipoDe(i, s.id), color: colores.get(g.titulo) });
    }
  }
  // Una misma pieza puede venir por dos fuentes: se queda la primera.
  const unicas = new Set();
  return out.filter((i) => !unicas.has(i.url) && unicas.add(i.url))
            .sort((a, b) => new Date(b.fecha) - new Date(a.fecha));
}

// ───────────────────────── cabecera y controles ─────────────────────────
function pintarTodo() {
  pintarCabecera(); pintarCifras(); pintarControles(); pintar();
}

function pintarCabecera() {
  const hoy = new Date();
  $("#fecha-hoy").textContent = mayus(fmtHoy.format(hoy));
  const inicioAno = new Date(hoy.getFullYear(), 0, 0);
  $("#numero").textContent = `Nº ${Math.floor((hoy - inicioAno) / DIA_MS)}`;
  if (!datos.actualizado) { $("#semana").textContent = "Aún no hay contenido recopilado."; return; }
  const n = datos.dias_visibles || 7;
  $("#semana").textContent = `Lo publicado en los últimos ${n} días · actualizado el ${fmtCompleta.format(new Date(datos.actualizado))}`;
}

function minutosTexto(seg) {
  const m = Math.round(seg / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

function pintarCifras() {
  const c = { podcast: 0, video: 0, articulo: 0, pago: 0, segundos: 0, nuevas: 0 };
  const unicas = new Set();
  for (const s of datos.secciones) for (const g of s.grupos) for (const f of g.fuentes) {
    c.pago += f.descartados_pago || 0;
    for (const i of f.items) {
      if (unicas.has(i.url)) continue;
      unicas.add(i.url);
      const t = tipoDe(i, s.id);
      c[t]++;
      if (t === "podcast") c.segundos += i.duracion_s || 0;
      if (esNueva(i.url)) c.nuevas++;
    }
  }
  const cifra = (n, txt, extra) => el("div", { class: "cifra" }, el("b", {}, String(n)), el("span", {}, txt), extra ? el("small", {}, extra) : null);
  const partes = [];
  if (c.nuevas) {
    partes.push(el("button", {
      class: `cifra nuevas${soloNuevas ? " activa" : ""}`, type: "button", "aria-pressed": String(soloNuevas),
      title: soloNuevas ? "Ver todo" : "Ver solo lo nuevo",
      onclick: () => { soloNuevas = !soloNuevas; pintarCifras(); pintar(); },
    }, el("b", {}, String(c.nuevas)), el("span", {}, c.nuevas === 1 ? "nueva desde tu última visita" : "nuevas desde tu última visita")));
  }
  partes.push(
    cifra(c.podcast, c.podcast === 1 ? "audio" : "audios", c.segundos ? minutosTexto(c.segundos) + " de escucha" : null),
    cifra(c.video, c.video === 1 ? "vídeo" : "vídeos"),
    cifra(c.articulo, c.articulo === 1 ? "artículo en abierto" : "artículos en abierto"));
  $("#cifras").replaceChildren(...partes);
  $("#pie-pago").textContent = c.pago
    ? `Estos días se han ocultado ${c.pago} ${c.pago === 1 ? "artículo" : "artículos"} por estar tras un muro de pago.` : "";
}

function contar(s) { return s.grupos.reduce((t, g) => t + g.fuentes.reduce((u, f) => u + f.items.length, 0), 0); }

function pintarControles() {
  $$(".vista").forEach((b) => b.classList.toggle("activa", b.dataset.vista === vista));

  const pest = $("#pestanas");
  pest.replaceChildren();
  const opciones = [{ id: "todo", titulo: "Todo", n: datos.secciones.reduce((t, s) => t + contar(s), 0) },
                    ...datos.secciones.map((s) => ({ id: s.id, titulo: s.titulo, n: contar(s) }))];
  if (!opciones.some((o) => o.id === seccionActiva)) seccionActiva = "todo";
  for (const o of opciones) {
    pest.append(el("button", {
      class: "pestana", role: "tab", "aria-selected": String(o.id === seccionActiva),
      onclick: () => { seccionActiva = o.id; grupoActivo = "todo"; localStorage.setItem("seccion", o.id); pintarControles(); pintar(); },
    }, o.titulo, el("span", { class: "num" }, String(o.n))));
  }

  // Un mismo tema puede estar en «Escuchar y ver» y en «Leer»: un solo chip para ambos.
  const temas = new Map();
  for (const s of seccionesVisibles()) for (const g of s.grupos)
    temas.set(g.titulo, (temas.get(g.titulo) || 0) + g.fuentes.reduce((u, f) => u + f.items.length, 0));
  if (!temas.has(grupoActivo)) grupoActivo = "todo";
  const chips = $("#chips");
  chips.replaceChildren();
  const chip = (titulo, n, color) => {
    const b = el("button", {
      class: `chip${grupoActivo === titulo ? " activo" : ""}`, type: "button", "aria-pressed": String(grupoActivo === titulo),
      onclick: () => { grupoActivo = titulo; pintarControles(); pintar(); },
    }, el("i"), titulo === "todo" ? "Todos los temas" : titulo, " ", el("small", {}, String(n)));
    if (color) b.style.setProperty("--c", color);
    chips.append(b);
  };
  chip("todo", [...temas.values()].reduce((a, b) => a + b, 0));
  for (const [t, n] of temas) chip(t, n, colores.get(t));
}

function pintar() {
  const main = $("#contenido");
  main.replaceChildren();
  if (!datos || !datos.secciones.length || !datos.actualizado) {
    main.append(el("div", { class: "vacio" }, el("h2", {}, "Preparando tu quiosco…"),
      el("p", {}, MODO.estatico ? "Todavía no hay contenido: vuelve en un rato."
                                : "Pulsa «Actualizar ahora» para recopilar lo publicado estos días.")));
    return;
  }
  vista === "feed" ? pintarFeed(main) : pintarFuentes(main);
}

function vacio(main) {
  main.append(el("div", { class: "vacio" }, el("h2", {}, "Nada por aquí"),
    el("p", {}, soloNuevas ? "Ya lo has visto todo. Pulsa la cifra de «nuevas» para volver a verlo todo." : "Prueba con otro tema o búsqueda.")));
}

// ───────────────────────── vista PORTADA ─────────────────────────
function pintarFeed(main) {
  const items = entradasPlanas();
  if (!items.length) return vacio(main);

  // Destacado: entre lo de las últimas 48 h con imagen y sin abrir, lo de la fuente
  // menos prolífica (una pieza rara dice más que la enésima noticia de una web que publica mucho).
  let resto = items;
  if (!busqueda()) {
    const destacado = elegirDestacado(items);
    if (destacado) {
      main.append(tarjetaFeed(destacado, true));
      resto = items.filter((i) => i !== destacado);
    }
  }
  const dias = new Map();
  for (const i of resto) {
    const d = new Date(i.fecha);
    const clave = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
    if (!dias.has(clave)) dias.set(clave, { fecha: d, items: [] });
    dias.get(clave).items.push(i);
  }
  let retraso = 0;
  for (const { fecha, items: lista } of dias.values()) {
    const sec = el("section", { class: "dia" },
      el("div", { class: "dia-cab" },
        el("h2", {}, el("span", { class: "dia-nombre" }, nombreDia(fecha)), el("span", { class: "dia-fecha" }, fmtCabFecha.format(fecha))),
        el("small", {}, `${lista.length} ${lista.length === 1 ? "pieza" : "piezas"}`)));
    const mosaico = el("div", { class: "mosaico" });
    for (const i of alternar(lista)) {
      const t = tarjetaFeed(i);
      t.style.animationDelay = `${Math.min(retraso++ * 22, 360)}ms`;
      mosaico.append(t);
    }
    sec.append(mosaico);
    main.append(sec);
  }
}

// Dentro de un día, alterna fuentes (la más reciente primero) para que una web que
// publica mucho no ocupe una fila entera seguida.
function alternar(lista) {
  const colas = new Map();
  for (const i of lista) (colas.get(i.fuente) || colas.set(i.fuente, []).get(i.fuente)).push(i);
  const out = [];
  while (colas.size) {
    for (const [f, cola] of colas) {
      out.push(cola.shift());
      if (!cola.length) colas.delete(f);
    }
  }
  return out;
}

function elegirDestacado(items) {
  const porFuente = new Map();
  for (const i of items) porFuente.set(i.fuente, (porFuente.get(i.fuente) || 0) + 1);
  const conImagen = items.filter((i) => i.imagen);
  const sinAbrir = conImagen.filter((i) => !vistos.has(i.url));
  const recientes = sinAbrir.filter((i) => Date.now() - new Date(i.fecha) < 2 * DIA_MS);
  const candidatos = recientes.length ? recientes : sinAbrir.length ? sinAbrir : conImagen;
  return [...candidatos].sort((a, b) => porFuente.get(a.fuente) - porFuente.get(b.fuente) || new Date(b.fecha) - new Date(a.fecha))[0];
}

function nombreDia(d) {
  const hoy = new Date(); hoy.setHours(0, 0, 0, 0);
  const dd = new Date(d); dd.setHours(0, 0, 0, 0);
  const dif = Math.round((hoy - dd) / DIA_MS);
  if (dif === 0) return "Hoy";
  if (dif === 1) return "Ayer";
  return mayus(fmtCabDia.format(d));
}

function iniciales(nombre) {
  return nombre.split(/[·(«]/)[0].trim().split(/\s+/).filter((w) => /^[A-ZÁÉÍÓÚÑ0-9]/.test(w)).slice(0, 2).map((w) => w[0]).join("") || nombre[0];
}

function banda(i) {
  return el("div", { class: "fbanda" }, el("span", {}, iniciales(i.fuente)));
}

function enlace(i, attrs, ...hijos) {
  const esAudio = i.audio && i.url === i.audio;
  return el("a", {
    href: i.url, target: "_blank", rel: "noopener", ...attrs,
    onclick: esAudio ? (ev) => { ev.preventDefault(); reproducir(i); } : () => marcarVisto(i.url),
    onauxclick: esAudio ? null : () => marcarVisto(i.url),
  }, ...hijos);
}

function clasesEstado(i) {
  return `${vistos.has(i.url) ? " visto" : ""}${esNueva(i.url) ? " nuevo" : ""}`;
}

function tarjetaFeed(i, destacada = false) {
  const card = el("article", { class: `${destacada ? "destacado " : ""}fcard${clasesEstado(i)}`, "data-url": i.url });
  card.style.setProperty("--c", i.color);

  if (i.imagen) {
    const media = enlace(i, { class: "fmedia", tabindex: "-1", "aria-hidden": "true" });
    const alFallar = () => { media.replaceWith(banda(i)); };
    if (i.tipo === "podcast") {
      const fondo = el("div", { class: "fondo" });
      fondo.style.backgroundImage = `url("${i.imagen.replace(/"/g, "%22")}")`;
      const img = el("img", { class: "portada", src: i.imagen, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
      img.onerror = alFallar;
      media.append(fondo, img);
    } else {
      const img = el("img", { class: "foto", src: i.imagen, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
      img.onerror = alFallar;
      media.append(img);
      if (i.tipo === "video") media.append(el("span", { class: "icono-video", html: SVG.play }));
    }
    if (i.duracion && i.tipo !== "articulo") media.append(el("span", { class: "duracion-img" }, i.duracion));
    card.append(media);
  } else if (!destacada) {
    card.append(banda(i));
  }

  const cuerpo = el("div", { class: "fcuerpo" });
  const sellos = el("div", { class: "sellos" },
    destacada ? el("span", { class: "sello" }, "Destacado") : null,
    i.seccion === "recomendaciones" ? el("span", { class: "sello" }, "Recomienda edulinchi") : null,
    esNueva(i.url) ? el("span", { class: "nuevo-sello" }, "Nuevo") : null);
  if (sellos.childElementCount) cuerpo.append(sellos);
  cuerpo.append(
    el("div", { class: "ffuente" },
      el("span", { class: "nombre" }, el("i"), el("span", {}, i.fuente)),
      el("span", { class: "tipo", html: `${SVG[i.tipo]} ${NOMBRE_TIPO[i.tipo]}` })),
    el("h3", { class: "ftitulo" }, enlace(i, {}, i.titulo)));
  if (i.resumen && i.tipo !== "video") cuerpo.append(el("p", { class: "fresumen" }, i.resumen));

  const fecha = new Date(i.fecha);
  const meta = [destacada ? fmtDia.format(fecha) : fmtHoraCorta.format(fecha), i.medio].filter(Boolean).join(" · ");
  const pie = el("div", { class: "fpie" }, el("span", { class: "fmeta" }, meta));
  if (i.audio) pie.append(botonEscuchar(i));
  cuerpo.append(pie);
  card.append(cuerpo);
  return card;
}

// ───────────────────────── vista POR FUENTES ─────────────────────────
function pintarFuentes(main) {
  const q = busqueda();
  for (const s of seccionesVisibles()) {
    // Una sección de un único tema con su mismo nombre no repite el título.
    const redundante = s.grupos.length === 1 && s.grupos[0].titulo === s.titulo;
    let cabecera = seccionActiva === "todo" && !redundante ? el("h2", { class: "seccion-titulo" }, s.titulo) : null;
    for (const g of s.grupos) {
      if (grupoActivo !== "todo" && g.titulo !== grupoActivo) continue;
      const conItems = [], vacias = [];
      for (const f of g.fuentes) {
        const items = f.items.filter((i) => coincide(i, f, q) && (!soloNuevas || esNueva(i.url)))
          .map((i) => ({ ...i, fuente: f.nombre, tipo: tipoDe(i, s.id), color: colores.get(g.titulo) }));
        (items.length || (!q && !soloNuevas && f.error) ? conItems : vacias).push([f, items]);
      }
      if ((q || soloNuevas) && !conItems.length) continue;
      if (cabecera) { main.append(cabecera); cabecera = null; }
      const total = conItems.reduce((t, [, it]) => t + it.length, 0);
      const bloque = el("section", { class: "grupo" },
        el("h2", {}, el("i"), g.titulo, el("small", {}, `${total} ${total === 1 ? "publicación" : "publicaciones"}`)));
      bloque.style.setProperty("--c", colores.get(g.titulo));
      const rejilla = el("div", { class: "rejilla" });
      for (const [f, items] of conItems) rejilla.append(tarjetaFuente(f, items, s.id));
      bloque.append(rejilla);
      if (vacias.length && !q && !soloNuevas) {
        bloque.append(el("details", { class: "sin-contenido" },
          el("summary", {}, `${vacias.length} ${vacias.length === 1 ? "fuente" : "fuentes"} sin nada estos días`),
          el("ul", {}, vacias.map(([f]) => el("li", {},
            f.web ? el("a", { href: f.web, target: "_blank", rel: "noopener" }, f.nombre) : f.nombre,
            f.descartados_pago ? ` — ${f.descartados_pago} ${f.descartados_pago === 1 ? "artículo descartado" : "artículos descartados"} por muro de pago` : " — nada nuevo")))));
      }
      main.append(bloque);
    }
  }
  if (!main.children.length) vacio(main);
}

function tarjetaFuente(f, items, seccionId) {
  const clave = `${seccionId}|${f.nombre}`;
  const filtrando = !!busqueda() || soloNuevas;
  const desplegada = abiertas.has(clave) || filtrando;
  const lista = el("ul", { class: "lista" });
  (desplegada ? items : items.slice(0, VISIBLES)).forEach((i) => lista.append(entradaLista(i)));
  const t = el("article", { class: "tarjeta" },
    el("div", { class: "tarjeta-cab" }, el("h3", {}, f.nombre),
      f.web ? el("a", { class: "ir", href: f.web, target: "_blank", rel: "noopener" }, "Ir a la fuente ↗") : null));
  if (f.error) t.append(el("p", { class: "error" }, f.error));
  t.append(lista);
  if (items.length > VISIBLES && !filtrando) {
    t.append(el("button", { class: "mas", type: "button", onclick: () => { desplegada ? abiertas.delete(clave) : abiertas.add(clave); pintar(); } },
      desplegada ? "Ver menos" : `Ver ${items.length - VISIBLES} más`));
  }
  if (f.descartados_pago) t.append(el("p", { class: "aviso-pago" }, `${f.descartados_pago} ${f.descartados_pago === 1 ? "artículo oculto" : "artículos ocultos"} por muro de pago`));
  return t;
}

function entradaLista(i) {
  const li = el("li", { class: `entrada${clasesEstado(i)}`, "data-url": i.url });
  if (i.imagen) {
    const img = el("img", { class: `miniatura${i.tipo === "podcast" ? "" : " ancha"}`, src: i.imagen, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
    img.onerror = () => img.remove();
    li.append(img);
  }
  li.append(el("div", { class: "txt" },
    enlace(i, { class: "titulo" }, esNueva(i.url) ? el("span", { class: "punto-nuevo", title: "Nuevo" }) : null, i.titulo),
    el("div", { class: "meta" }, [fmtDia.format(new Date(i.fecha)), i.duracion, i.medio].filter(Boolean).join(" · "))));
  if (i.audio) {
    const sonando = suena(i.audio);
    const b = el("button", { class: `play${sonando ? " sonando" : ""}`, type: "button", "aria-label": `Escuchar: ${i.titulo}`, "data-audio": i.audio, html: sonando ? SVG.pausa : SVG.play });
    b.style.setProperty("--c", i.color);
    b.addEventListener("click", () => reproducir(i));
    li.append(b);
  }
  return li;
}

// ───────────────────────── reproductor ─────────────────────────
const audio = $("#audio");
let velocidad = Number(localStorage.getItem("velocidad")) || 1;
let ultimoGuardado = 0;

const suena = (url) => audio.dataset.src === url && !audio.paused;

function etiquetaEscuchar(url, durS) {
  if (suena(url)) return "Sonando";
  const pos = posiciones[url];
  if (pos && durS && durS - pos > 30) return `Continuar · quedan ${Math.max(1, Math.round((durS - pos) / 60))} min`;
  return `Escuchar${durS ? " · " + minutosTexto(durS) : ""}`;
}

function botonEscuchar(i) {
  const sonando = suena(i.audio);
  const b = el("button", { class: `escuchar${sonando ? " sonando" : ""}`, type: "button", "data-audio": i.audio, "data-dur": String(i.duracion_s || 0) },
    el("span", { class: "circ", html: sonando ? SVG.pausa : SVG.play }), el("span", { class: "etq" }, etiquetaEscuchar(i.audio, i.duracion_s)));
  b.addEventListener("click", () => reproducir(i));
  return b;
}

function reproducir(i) {
  marcarVisto(i.url);
  if (audio.dataset.src === i.audio) { audio.paused ? audio.play() : audio.pause(); return; }
  audio.dataset.src = i.audio;
  audio.src = i.audio;
  audio.defaultPlaybackRate = audio.playbackRate = velocidad;
  $("#rep-fuente").textContent = i.fuente;
  $("#rep-titulo").textContent = i.titulo;
  $("#rep-img").src = i.imagen || "";
  $("#reproductor").hidden = false;
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: i.titulo, artist: i.fuente, album: "Mi Quiosco",
      artwork: i.imagen ? [{ src: i.imagen, sizes: "512x512" }] : [],
    });
  }
  audio.play().catch(() => {});
}

// Retoma donde lo dejaste (si quedaba más de medio minuto).
audio.addEventListener("loadedmetadata", () => {
  const pos = posiciones[audio.dataset.src];
  if (pos > 15 && (!audio.duration || pos < audio.duration - 30)) audio.currentTime = pos;
  audio.playbackRate = velocidad;
});
audio.addEventListener("timeupdate", () => {
  const ahora = Date.now();
  if (ahora - ultimoGuardado < 5000 || !audio.dataset.src || audio.currentTime < 15) return;
  ultimoGuardado = ahora;
  delete posiciones[audio.dataset.src];           // reinserta al final: así se olvidan primero los más viejos
  posiciones[audio.dataset.src] = Math.floor(audio.currentTime);
  const claves = Object.keys(posiciones);
  for (const k of claves.slice(0, Math.max(0, claves.length - 80))) delete posiciones[k];
  memoria.guardar("posiciones", posiciones);
});
audio.addEventListener("ended", () => {
  delete posiciones[audio.dataset.src];
  memoria.guardar("posiciones", posiciones);
  sincronizarBotones();
});

function pintarVelocidad() { $("#rep-velocidad").textContent = `${String(velocidad).replace(".", ",")}×`; }
$("#rep-velocidad").addEventListener("click", () => {
  velocidad = VELOCIDADES[(VELOCIDADES.indexOf(velocidad) + 1) % VELOCIDADES.length] || 1;
  audio.playbackRate = audio.defaultPlaybackRate = velocidad;
  localStorage.setItem("velocidad", String(velocidad));
  pintarVelocidad();
});
pintarVelocidad();

if ("mediaSession" in navigator) {
  const ms = navigator.mediaSession;
  ms.setActionHandler("play", () => audio.play());
  ms.setActionHandler("pause", () => audio.pause());
  ms.setActionHandler("seekbackward", () => { audio.currentTime = Math.max(0, audio.currentTime - 15); });
  ms.setActionHandler("seekforward", () => { audio.currentTime = Math.min(audio.duration || 1e9, audio.currentTime + 30); });
  try { ms.setActionHandler("seekto", (d) => { audio.currentTime = d.seekTime; }); } catch { /* no soportado */ }
}

function sincronizarBotones() {
  $$("[data-audio]").forEach((b) => {
    const mio = suena(b.dataset.audio);
    b.classList.toggle("sonando", mio);
    if (b.classList.contains("escuchar")) {
      b.querySelector(".circ").innerHTML = mio ? SVG.pausa : SVG.play;
      b.querySelector(".etq").textContent = etiquetaEscuchar(b.dataset.audio, Number(b.dataset.dur));
    } else {
      b.innerHTML = mio ? SVG.pausa : SVG.play;
    }
  });
}
audio.addEventListener("play", sincronizarBotones);
audio.addEventListener("pause", sincronizarBotones);
$("#rep-cerrar").addEventListener("click", () => {
  audio.pause(); audio.removeAttribute("src"); delete audio.dataset.src; audio.load();
  $("#reproductor").hidden = true;
  sincronizarBotones();
});

// ───────────────────────── actualización ─────────────────────────
let sondeo = null;

async function actualizar() {
  const r = await fetch("/api/actualizar", { method: "POST" });
  if (r.status === 202 || r.status === 409) vigilar();
}

function vigilar() {
  clearInterval(sondeo);
  sondeo = setInterval(leerEstado, 1200);
  leerEstado();
}

async function leerEstado() {
  const e = await (await fetch("/api/estado")).json();
  const btn = $("#btn-actualizar"), caja = $("#estado");
  if (e.en_curso) {
    btn.disabled = true; btn.classList.add("girando");
    btn.querySelector("span").textContent = "Actualizando…";
    const pct = e.total ? Math.round((e.hechas / e.total) * 100) : 0;
    caja.replaceChildren(
      el("div", {}, e.total ? `Leyendo fuentes y comprobando muros de pago… ${e.hechas}/${e.total}` : "Empezando…"),
      el("div", { class: "barra-progreso" }, el("i", { style: `width:${pct}%` })));
    if (!sondeo) vigilar();
    return;
  }
  btn.disabled = false; btn.classList.remove("girando");
  btn.querySelector("span").textContent = "Actualizar ahora";
  const proxima = e.proxima_automatica ? `Próxima actualización: ${fmtCompleta.format(new Date(e.proxima_automatica))}` : "";
  caja.replaceChildren(el("div", {}, e.error ? `Error al actualizar: ${e.error}` : proxima));
  if (sondeo) { clearInterval(sondeo); sondeo = null; await cargar(); }
}

if (MODO.estatico) {
  // Sin servidor no hay botón: GitHub actualiza el contenido cada mañana.
  $("#btn-actualizar").remove();
  $$(".solo-local").forEach((n) => n.remove());
  $("#estado").textContent = "Se actualiza sola cada mañana.";
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
} else {
  $("#btn-actualizar").addEventListener("click", actualizar);
}
$("#buscador").addEventListener("input", pintar);
$("#buscador").addEventListener("keydown", (ev) => { if (ev.key === "Escape") { ev.target.value = ""; pintar(); ev.target.blur(); } });
document.addEventListener("keydown", (ev) => {
  if (ev.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName)) { ev.preventDefault(); $("#buscador").focus(); }
});
$$(".vista").forEach((b) => b.addEventListener("click", () => {
  vista = b.dataset.vista; localStorage.setItem("vista", vista); pintarControles(); pintar();
}));
// Al salir se apunta lo que había, para marcar como «nuevo» lo que llegue después.
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") guardarVisita(); });
window.addEventListener("pagehide", guardarVisita);

cargar().then(() => { if (!MODO.estatico) leerEstado(); });
// Si la app se queda abierta, recoge la actualización diaria.
setInterval(async () => {
  if (sondeo) return;
  try {
    const nuevos = await (await fetch(URL_DATOS, { cache: "no-cache" })).json();
    if (nuevos.actualizado !== datos?.actualizado) await cargar();
    if (!MODO.estatico) leerEstado();
  } catch { /* sin conexión: ya se intentará en la próxima vuelta */ }
}, 5 * 60 * 1000);
