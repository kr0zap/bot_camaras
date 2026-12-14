"""Bot de Telegram con IA (Groq) para buscar camaras a pedido.

Ejemplos de mensajes:
  "busca una canon powershot bajo 50 lucas"
  "hay alguna instax usada?"
  "camaras analogas hasta 80 mil en yapo"
"""
import json, os, re, sqlite3, sys, threading, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
import requests
import bot  # reutiliza fuentes y filtros del bot de avisos

CFG = bot.CFG
TG = f"https://api.telegram.org/bot{CFG.get('telegram_token', '')}"
FUENTES = {"mercadolibre": bot.mercadolibre, "yapo": bot.yapo, "pulga": bot.pulga, "tiendas": bot.tiendas, "ebay": bot.ebay}

PROMPT = """Eres el asistente de un bot que busca camaras fotograficas baratas en Chile.
Del mensaje del usuario extrae una busqueda y responde SOLO con JSON valido:
{"accion": "buscar" | "alerta" | "ver_alertas" | "borrar_alerta" | "charla",
 "numero": "solo si accion=borrar_alerta: numero de la alerta",
 "busqueda": "texto corto para el buscador, ej 'canon powershot'",
 "coincidir": lista de 3 a 15 palabras sueltas que, si aparece CUALQUIERA en un titulo, ese producto calza con lo pedido.
   Incluye la palabra pedida en singular y sinonimos, lineas y modelos tipicos.
   Ej compacta -> ["compacta","powershot","coolpix","cybershot","lumix","easyshare","ixus","finepix","digital"];
   instax -> ["instax"]; nikon reflex -> ["nikon"]; nikon coolpix -> ["coolpix"].
   IMPORTANTE: si nombra una marca o modelo, incluye SOLO esa marca/modelo (nunca otras marcas ni palabras como "digital" o "camara"). Si pide algo general ("camaras"), lista vacia.,
 "precio_max": entero en CLP (\"50 lucas\" = 50000; si no dice, 70000;
   si dice "del precio que sea", "sin limite", "cualquier precio" o similar, usa 5000000),
 "precio_min": entero en CLP (si no dice, 10000),
 "fuentes": lista entre ["mercadolibre","yapo","pulga","tiendas","ebay"] (si no dice, todas),
 "respuesta": "solo si accion=charla: respuesta breve en espanol chileno"}
Usa accion=alerta si pide que le avisen/notifiquen a futuro ("avisame", "alertame", "si aparece", "si baja").
Usa accion=ver_alertas si pregunta por sus alertas; borrar_alerta si quiere quitar una.
Usa accion=charla solo si el mensaje no pide buscar nada (saludos, dudas generales sobre camaras)."""


GROQ_LOCK = threading.Lock()  # una llamada a Groq a la vez: evita el error 429 (demasiadas peticiones)


MODELOS = CFG.get("groq_modelos", ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"])
_agotado_hasta = {}  # modelo -> hora en que vuelve a estar disponible


def groq(sistema, usuario):
    """Llama a Groq. El plan gratis da ~100 consultas/dia POR MODELO: si uno se agota (429), pasa al siguiente."""
    with GROQ_LOCK:
        for _ in range(8):
            libres = [m for m in MODELOS if _agotado_hasta.get(m, 0) <= time.time()]
            if not libres:
                break
            modelo = libres[0]
            r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                              headers={"Authorization": f"Bearer {CFG['groq_api_key']}"},
                              json={"model": modelo, "response_format": {"type": "json_object"}, "temperature": 0,
                                    "messages": [{"role": "system", "content": sistema},
                                                 {"role": "user", "content": usuario}]}, timeout=90)
            if r.status_code == 429:
                espera = float(r.headers.get("retry-after", 10))
                if espera <= 10:  # limite por minuto: esperar un poco y reintentar el mismo
                    time.sleep(espera)
                else:  # limite diario: dejar este modelo descansar
                    _agotado_hasta[modelo] = time.time() + espera
                    print(f"Groq: {modelo} agotado por {espera / 60:.0f} min, uso otro", flush=True)
                continue
            r.raise_for_status()
            return json.loads(r.json()["choices"][0]["message"]["content"])
    raise RuntimeError("se acabó la cuota gratis de la IA por ahora, intenta más tarde")


def ia(mensaje):
    return groq(PROMPT, mensaje)


def norm(s):
    return unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()


def buscar(p):
    """Busca con los parametros que entrego la IA y devuelve lista ordenada por precio."""
    q = p.get("busqueda") or "camara"
    bot.PRECIO_MAX = int(p.get("precio_max") or 70000)
    bot.PRECIO_MIN = int(p.get("precio_min") or 10000)
    bot._pulga_cache = None
    # palabras que el titulo debe contener (en singular: "compactas" -> "compact")
    raiz = lambda w: re.sub(r"(es|as|os|s|a|o)$", "", w) if len(w) > 4 else w
    GENERICAS = {"camara", "fotografica", "foto", "buena", "barata", "usada", "nueva", "busco", "buscame"}
    # palabras demasiado generales no sirven para filtrar (calzan con cualquier camara)
    NO_FILTRAN = {"camara", "digital", "foto", "fotografica", "fotografia", "usada", "nueva", "kit"}
    MARCAS = r"canon|nikon|sony|fuji|olympus|kodak|panasonic|lumix|pentax|leica|ricoh|samsung|casio|instax|polaroid|gopro|minolta|yashica"
    hay_marca = re.search(MARCAS, norm(q))  # con marca, las palabras generales sobran
    coincidir = [raiz(norm(w)) for w in (p.get("coincidir") or [])
                 if w.strip() and not (hay_marca and raiz(norm(w)) in {raiz(x) for x in NO_FILTRAN})]
    palabras = [raiz(w) for w in norm(q).split() if len(w) > 2 and raiz(w) not in {raiz(g) for g in GENERICAS}]
    def correr(nombre):
        try:
            items = FUENTES[nombre](q)
            print(f"[{nombre}] {len(items)} items", flush=True)
            return items
        except Exception as e:
            print(f"[{nombre}] error: {e}", flush=True)
            return []

    nombres = [n for n in (p.get("fuentes") or FUENTES) if n in FUENTES]
    with ThreadPoolExecutor(len(nombres) or 1) as ex:  # todas las fuentes a la vez
        todos = [it for items in ex.map(correr, nombres) for it in items]
    # Etapa 1: filtro rapido por precio y palabras (deja pasar dudosos, la IA decide despues)
    vistos, candidatos = set(), []
    for fuente, titulo, precio, url in todos:
        if url in vistos or not (bot.PRECIO_MIN <= precio <= bot.PRECIO_MAX):
            continue
        t = norm(titulo)
        if coincidir:
            ok = any(w in t for w in coincidir)
        elif palabras:
            ok = all(w in t for w in palabras)
        else:
            ok = bot.es_camara(titulo, precio)
        if ok:
            vistos.add(url)
            candidatos.append((fuente, titulo, precio, url))
    # Etapa 2: la IA revisa cada titulo y descarta accesorios y cosas que no calzan
    clave = norm(q) + "|" + ",".join(sorted(coincidir))  # misma busqueda = misma clave de cache
    res = verificar_ia(p.get("pedido") or q, candidatos, clave, estricto=p.get("estricto", False))
    return sorted(res, key=lambda x: x[2])


VERIFICAR = """Te paso un pedido de un usuario que busca camaras fotograficas y una lista numerada de titulos de publicaciones.
Devuelve SOLO JSON: {"si": [numeros de los titulos que SI calzan]}.
Un titulo calza solo si:
- Es una CAMARA FOTOGRAFICA completa (digital, compacta, reflex, mirrorless, analoga/rollo, instantanea, de accion si la pide).
  Un "body"/"cuerpo" o un kit camara+lente SI cuenta.
- NO es accesorio ni repuesto: lentes sueltos, flashes, disparadores, baterias, cargadores, fundas, bolsos, tripodes,
  rollos/peliculas/papel instantaneo, correas, adaptadores, parasoles, filtros, tarjetas, soportes, microfonos, etc.
- NO es camara de seguridad, webcam, endoscopio, juguete, celular ni dron.
- Cumple lo pedido: si pide una marca o modelo, debe ser ESA marca/modelo; si pide un tipo (compacta, reflex, analoga),
  debe ser de ese tipo (usa tu conocimiento de modelos: ej. Canon PowerShot y Nikon Coolpix son compactas, Canon T6 es reflex).
Si dudas, descartalo."""


def verificar_ia(pedido, items, clave="", estricto=False):
    """La IA revisa los titulos. Guarda lo ya revisado (cache) para no gastar cuota en titulos repetidos.
    estricto=True (alertas): si la IA no responde, lo no revisado se deja para la proxima vez en vez de enviarlo."""
    if not items or "PEGAR" in CFG.get("groq_api_key", "PEGAR"):
        return items
    c = db()
    cache = dict(c.execute("SELECT titulo, ok FROM verif WHERE clave=?", (clave,)).fetchall())
    ok = [it for it in items if cache.get(it[1]) == 1]
    nuevos = list({it[1]: it for it in items if it[1] not in cache}.values())
    for i in range(0, len(nuevos), 80):  # tandas grandes = menos consultas (limite diario de Groq)
        lote = nuevos[i:i + 80]
        lista = "\n".join(f"{n}. {it[1]}" for n, it in enumerate(lote, 1))
        try:
            si = {int(x) for x in groq(VERIFICAR, f"Pedido: {pedido}\n\nTitulos:\n{lista}").get("si", [])}
            c.executemany("INSERT OR REPLACE INTO verif VALUES (?,?,?)",
                          [(clave, it[1], int(n in si)) for n, it in enumerate(lote, 1)])
            c.commit()
            aprobados = {it[1] for n, it in enumerate(lote, 1) if n in si}
        except Exception as e:  # si la IA falla, usamos el filtro clasico (sin guardar en cache)
            print("verificacion IA fallo:", e)
            aprobados = set() if estricto else {it[1] for it in lote if bot.es_camara(it[1], it[2])}
        ok += [it for it in items if it[1] in aprobados]
    return ok


def clp(n):
    return f"${n:,}".replace(",", ".")


def foto(url):
    """Saca la imagen principal de la publicacion (og:image)."""
    try:
        html = requests.get(url, headers=bot.HDR, timeout=15).text
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html) or \
            re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html)
        if m:
            img = m.group(1).replace("&amp;", "&")
            return "https:" + img if img.startswith("//") else img
    except Exception:
        pass
    return None


LOCK = threading.Lock()  # buscar() usa variables globales de bot.py: una busqueda a la vez
DB_PATH = os.path.join(bot.BASE, "alertas.db")


def db():
    c = sqlite3.connect(DB_PATH)
    c.execute("CREATE TABLE IF NOT EXISTS alertas (id INTEGER PRIMARY KEY, chat_id TEXT, busqueda TEXT,"
              " precio_min INT, precio_max INT, fuentes TEXT, creada REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS alerta_vistos (alerta_id INT, url TEXT, precio INT,"
              " PRIMARY KEY (alerta_id, url))")
    c.execute("CREATE TABLE IF NOT EXISTS meta (clave TEXT PRIMARY KEY, valor REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS verif (clave TEXT, titulo TEXT, ok INT, PRIMARY KEY (clave, titulo))")
    return c


def revisar_si_toca():
    """Revisa las alertas solo si paso el intervalo desde la ultima revision (modo Actions)."""
    c = db()
    row = c.execute("SELECT valor FROM meta WHERE clave='ultima_revision'").fetchone()
    if row and time.time() - row[0] < CFG.get("alertas_cada_min", 60) * 60:
        return
    c.execute("INSERT OR REPLACE INTO meta VALUES ('ultima_revision', ?)", (time.time(),))
    c.commit()
    try:
        revisar_alertas()
    except Exception as e:
        print("error alertas:", e)


def buscar_seguro(p):
    with LOCK:
        return buscar(p), bot.PRECIO_MIN, bot.PRECIO_MAX


def enviar(chat_id, texto):
    requests.post(f"{TG}/sendMessage", json={"chat_id": chat_id, "text": texto[:4000]})


def enviar_lista(chat_id, items, prefijo=lambda it: ""):
    """Busca las fotos en paralelo y despues envia todo de corrido."""
    with ThreadPoolExecutor(10) as ex:
        fotos = list(ex.map(lambda it: foto(it[3]), items))
    for it, img in zip(items, fotos):
        fuente, titulo, precio, url = it[:4]
        caption = f"{prefijo(it)}{clp(precio)} - {titulo}\n{fuente}\n{url}"
        if img and requests.post(f"{TG}/sendPhoto", json={"chat_id": chat_id, "photo": img,
                                                          "caption": caption[:1024]}).ok:
            continue
        enviar(chat_id, caption)


def joyita(precio, todos):
    """Marca como joyita lo que esta 30% o mas bajo la mediana de la misma busqueda."""
    precios = sorted(x[2] for x in todos)
    if len(precios) < 6:  # con pocos resultados no hay con que comparar
        return False
    return precio <= precios[len(precios) // 2] * 0.7


# ---------------- Alertas ----------------
def crear_alerta(chat_id, p):
    res, pmin, pmax = buscar_seguro(p)
    c = db()
    cur = c.execute("INSERT INTO alertas (chat_id, busqueda, precio_min, precio_max, fuentes, creada) VALUES (?,?,?,?,?,?)",
                    (str(chat_id), p.get("busqueda") or "camara", pmin, pmax, json.dumps({"fuentes": p.get("fuentes") or [], "coincidir": p.get("coincidir") or [],
                                                    "pedido": p.get("pedido", "")}), time.time()))
    aid = cur.lastrowid
    c.executemany("INSERT OR REPLACE INTO alerta_vistos VALUES (?,?,?)", [(aid, it[3], it[2]) for it in res])
    c.commit()
    enviar(chat_id, f"🔔 Alerta #{aid} creada: {p.get('busqueda')} entre {clp(pmin)} y {clp(pmax)}.\n"
                    f"Hoy hay {len(res)} publicaciones; te aviso cuando aparezca una nueva o baje de precio.\n"
                    f"Escribe /alertas para verlas o /borrar {aid} para quitarla.")


def listar_alertas(chat_id):
    filas = db().execute("SELECT id, busqueda, precio_min, precio_max FROM alertas WHERE chat_id=?", (str(chat_id),)).fetchall()
    if not filas:
        return enviar(chat_id, "No tienes alertas. Ej: \"avísame si aparece una canon bajo 50 lucas\".")
    enviar(chat_id, "🔔 Tus alertas:\n" + "\n".join(f"#{i} {b} ({clp(a)} - {clp(z)})" for i, b, a, z in filas)
           + "\n\nPara quitar una: /borrar <número>")


def borrar_alerta(chat_id, aid):
    c = db()
    n = c.execute("DELETE FROM alertas WHERE id=? AND chat_id=?", (aid, str(chat_id))).rowcount
    c.execute("DELETE FROM alerta_vistos WHERE alerta_id=?", (aid,))
    c.commit()
    enviar(chat_id, f"Alerta #{aid} borrada ✅" if n else f"No encontré la alerta #{aid}.")


def revisar_alertas():
    c = db()
    for aid, chat_id, busq, pmin, pmax, fuentes in c.execute(
            "SELECT id, chat_id, busqueda, precio_min, precio_max, fuentes FROM alertas").fetchall():
        try:
            extra = json.loads(fuentes)
            if isinstance(extra, list):  # alertas antiguas
                extra = {"fuentes": extra}
            res, _, _ = buscar_seguro({"busqueda": busq, "precio_min": pmin, "precio_max": pmax, **extra,
                                       "estricto": True})
        except Exception as e:
            print(f"[alerta {aid}] error: {e}")
            continue
        nuevas, bajas = [], []
        for it in res:
            row = c.execute("SELECT precio FROM alerta_vistos WHERE alerta_id=? AND url=?", (aid, it[3])).fetchone()
            if row is None:
                nuevas.append(it)
            elif it[2] < row[0]:
                bajas.append(it + (row[0],))
            elif it[2] == row[0]:
                continue
            c.execute("INSERT OR REPLACE INTO alerta_vistos VALUES (?,?,?)", (aid, it[3], it[2]))
        c.commit()
        print(f"[alerta {aid}] {busq}: {len(nuevas)} nuevas, {len(bajas)} bajas", flush=True)
        if nuevas or bajas:
            enviar(chat_id, f"🔔 Alerta #{aid} ({busq}): {len(nuevas)} nuevas, {len(bajas)} bajaron de precio")
            enviar_lista(chat_id, nuevas, lambda it: "💎 JOYITA · " if joyita(it[2], res) else "🆕 ")
            enviar_lista(chat_id, bajas, lambda it: f"🔻 antes {clp(it[4])} → ahora ")


def ciclo_alertas():
    cada = CFG.get("alertas_cada_min", 60) * 60
    while True:
        time.sleep(cada)
        try:
            revisar_alertas()
        except Exception as e:
            print("error alertas:", e)


# ---------------- Chat ----------------
def atender(chat_id, texto):
    if texto.startswith("/alertas"):
        return listar_alertas(chat_id)
    m = re.match(r"/borrar\s+#?(\d+)", texto)
    if m:
        return borrar_alerta(chat_id, int(m.group(1)))
    try:
        p = ia(texto)
    except Exception as e:
        return enviar(chat_id, f"No pude entender el mensaje (error IA: {e})")
    p["pedido"] = texto  # el verificador usa el mensaje original
    accion = p.get("accion")
    if accion == "charla":
        return enviar(chat_id, p.get("respuesta") or "Dime qué cámara buscas y tu tope de precio 📷")
    if accion == "ver_alertas":
        return listar_alertas(chat_id)
    if accion == "borrar_alerta" and p.get("numero"):
        return borrar_alerta(chat_id, int(p["numero"]))
    enviar(chat_id, "Buscando… ⏳")
    if accion == "alerta":
        return crear_alerta(chat_id, p)
    res, pmin, pmax = buscar_seguro(p)
    cab = f"🔎 {p.get('busqueda')} entre {clp(pmin)} y {clp(pmax)}"
    if not res:
        return enviar(chat_id, cab + "\n\nNo encontré nada por ahora 😕. Si quieres, dime \"avísame\" y te aviso cuando aparezca.")
    maxi = CFG.get("telegram_max_resultados", 10)
    enviar(chat_id, f"{cab}: {len(res)} resultados" + (f", te muestro los {maxi} más baratos" if len(res) > maxi else ""))
    enviar_lista(chat_id, res[:maxi], lambda it: "💎 JOYITA · " if joyita(it[2], res) else "")


def main(minutos=None):
    """Escucha Telegram. Sin 'minutos' corre para siempre (PC); con 'minutos' atiende un rato y termina (Actions)."""
    permitidos = {str(x) for x in CFG.get("telegram_permitidos", [])}
    if minutos is None:
        threading.Thread(target=ciclo_alertas, daemon=True).start()
        print(f"Bot de Telegram escuchando (alertas cada {CFG.get('alertas_cada_min', 60)} min)... Ctrl+C para salir")
    fin = time.time() + minutos * 60 if minutos else None
    hilos, offset = [], 0
    if minutos:  # en Actions las alertas se revisan dentro de esta misma ejecucion
        h = threading.Thread(target=revisar_si_toca, daemon=True)
        h.start()
        hilos.append(h)
    while fin is None or time.time() < fin:
        espera = 50 if fin is None else max(1, min(50, int(fin - time.time())))
        try:
            upd = requests.get(f"{TG}/getUpdates", params={"timeout": espera, "offset": offset}, timeout=espera + 10).json()
        except Exception as e:
            print("error Telegram:", e); time.sleep(5); continue
        for u in upd.get("result", []):
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            chat_id, texto = m.get("chat", {}).get("id"), m.get("text", "")
            if not chat_id or not texto:
                continue
            if permitidos and str(chat_id) not in permitidos:
                enviar(chat_id, f"Bot privado. Tu chat id es {chat_id}.")
                continue
            if texto.startswith("/start"):
                enviar(chat_id, "Hola 👋 Puedo:\n• Buscar: \"canon compacta bajo 50 lucas\"\n"
                                "• Avisarte: \"avísame si aparece una instax bajo 60 mil\"\n"
                                "• /alertas para ver tus alertas, /borrar <n> para quitar una")
                continue
            print(f"> {texto}", flush=True)
            # cada mensaje en su propio hilo para no bloquear a otros usuarios
            h = threading.Thread(target=atender_seguro, args=(chat_id, texto), daemon=True)
            h.start()
            hilos.append(h)
    # modo Actions: termina las busquedas en curso y marca los mensajes como leidos en Telegram
    for h in hilos:
        h.join(timeout=300)
    if offset:
        requests.get(f"{TG}/getUpdates", params={"timeout": 0, "offset": offset}, timeout=15)


def atender_seguro(chat_id, texto):
    try:
        atender(chat_id, texto)
    except Exception as e:
        enviar(chat_id, f"Error: {e}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--revisar"]:  # fuerza una revision de alertas ahora
        revisar_alertas()
    elif sys.argv[1:2] == ["--minutos"]:  # GitHub Actions: atiende mensajes N minutos y termina
        main(float(sys.argv[2]))
    elif len(sys.argv) > 1:  # prueba sin Telegram: python chat.py "instax usada"
        p = ia(" ".join(sys.argv[1:]))
        p["pedido"] = " ".join(sys.argv[1:])
        print(p)
        for it in buscar(p)[:10]:
            print(clp(it[2]), "|", it[0], "|", it[1])
    else:
        main()
