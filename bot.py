"""Bot de ofertas de camaras fotograficas en Chile (<= PRECIO_MAX) con aviso por WhatsApp (CallMeBot)."""
import json, os, re, sqlite3, sys, time, urllib.parse
import requests
import socket
import urllib3.util.connection as _u3

# Los servidores de GitHub no tienen IPv6: forzar IPv4 evita "Network is unreachable" en algunas tiendas
_u3.allowed_gai_family = lambda: socket.AF_INET
from bs4 import BeautifulSoup

BASE = os.path.dirname(os.path.abspath(__file__))
# Configuracion: config.json en local; en GitHub Actions las claves vienen de Secrets (variables de entorno)
_cfg_path = os.path.join(BASE, "config.json")
CFG = json.load(open(_cfg_path, encoding="utf-8-sig")) if os.path.exists(_cfg_path) else {}
for _k in ["telefono", "apikey", "ml_client_id", "ml_client_secret", "ebay_client_id", "ebay_client_secret",
           "telegram_token", "groq_api_key"]:
    if os.environ.get(_k.upper()):
        CFG[_k] = os.environ[_k.upper()]
PRECIO_MAX = CFG.get("precio_max", 70000)
PRECIO_MIN = CFG.get("precio_min", 10000)  # evita accesorios/estafas
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
       "Accept-Language": "es-CL,es;q=0.9"}

BUSQUEDAS = ["camara fotografica", "camara digital", "camara reflex", "camara mirrorless",
             "camara compacta", "canon powershot", "sony cybershot", "nikon coolpix",
             "camara analoga", "instax", "lumix", "fujifilm camara"]
INCLUIR = re.compile(r"c[aá]mara|powershot|cyber.?shot|coolpix|lumix|instax|eos|alpha|reflex|r[eé]flex|mirrorless|nikon|canon|fujifilm|olympus|kodak|polaroid|gopro", re.I)
EXCLUIR = re.compile(r"seguridad|vigilancia|\bip\b|wifi|endosc|borosc|spy|nanny|drone?\b|interior|exterior|monitor|beb[eé]|espia|esp[ií]a|domo|cctv|dvr|bater[ií]a|cargador|funda|estuche|bolso|tr[ií]pode|tapa|correa|memoria|sd\b|micro.?sd|repuesto|pantalla|carcasa|web.?cam|webcam|dashcam|retroceso|auto|veh[ií]culo|trail|caza|juguete|ni[ñn]os|infantil|celular|smartphone|filtro|flash|soporte|gimbal|mica|protector"
                     r"|para c[aá]maras?|llavero|rompecabezas|puzzle|sacapuntas|peluche|\btaza\b|sticker|adhesivo|\biman\b|im[aá]n\b|decorativ|adorno|miniatura|maqueta|figura|polera|p[oó]ster|cuadro|\blibro\b|alcanc[ií]a|l[aá]piz|goma|cojin|coj[ií]n|para (canon|nikon|sony|fuji\w*|olympus|panasonic|pentax)|trigger|yongnuo|godox|transmisor|receptor|parasol|bracket|\blens\b|\bmh-\d|pinza|sostener|\bfilms?\b|pel[ií]cula|papel|shoots?|shots|\bfotos\b|micr[oó]fono|disparador|remoto"
                     r"|temporizador|interval|adaptador|convertidor|teleplus|empu[ñn]adura|limpieza|cubierta|\baros\b"
                     r"|iphone|monopie|\bluz\b|l[aá]mpara|\bled\b|coupler|dummy|smallrig|ulanzi|correa|grip|desechable", re.I)

LENTE = re.compile(r"\blente\b|objetivo|nikkor|\d+\s?-\s?\d+\s?mm|\bf/?\d", re.I)


def es_camara(titulo, precio):
    if not (PRECIO_MIN <= precio <= PRECIO_MAX) or EXCLUIR.search(titulo):
        return False
    if LENTE.search(titulo) and not re.search(r"c[aá]mara|camera|body|cuerpo", titulo, re.I):
        return False  # es solo un lente
    return bool(INCLUIR.search(titulo))


def num(s):
    d = re.sub(r"[^\d]", "", str(s))
    return int(d) if d else 0


# ---------------- Fuentes ----------------
_ml_token = None


def ml_token():
    """Token de app de desarrollador MercadoLibre (client_credentials)."""
    global _ml_token
    if _ml_token is None:
        r = requests.post("https://api.mercadolibre.com/oauth/token", data={
            "grant_type": "client_credentials",
            "client_id": CFG["ml_client_id"], "client_secret": CFG["ml_client_secret"]}, timeout=20)
        r.raise_for_status()
        _ml_token = r.json()["access_token"]
    return _ml_token


def mercadolibre(q):
    if "PEGAR" in CFG.get("ml_client_id", "PEGAR") + CFG.get("ml_client_secret", "PEGAR"):
        return []
    r = requests.get("https://api.mercadolibre.com/sites/MLC/search",
                     params={"q": q, "price": f"*-{PRECIO_MAX}", "limit": 50},
                     headers={"Authorization": f"Bearer {ml_token()}"}, timeout=20)
    r.raise_for_status()
    return [("MercadoLibre", it["title"], int(it["price"]), it["permalink"]) for it in r.json().get("results", [])]


_yapo_hecho = False


def yapo(q):
    """Busca en la categoria 'Camaras y foto' de Yapo con su buscador (?q=keyword.xxx)."""
    from concurrent.futures import ThreadPoolExecutor
    base = "https://www.yapo.cl/electronica-audio-video-foto-camaras-y-foto"
    busq = urllib.parse.quote_plus(q)

    def pagina(pag):
        url = (base if pag == 1 else f"{base}.{pag}") + f"?q=keyword.{busq}"
        try:
            r = requests.get(url, headers=HDR, timeout=20)
            cards = BeautifulSoup(r.text, "html.parser").select("a.item-card-link")
            if pag == 1 and not cards:
                print(f"[yapo] pagina 1 sin resultados: HTTP {r.status_code}, {len(r.text)} bytes", flush=True)
            return cards
        except Exception as e:
            print(f"[yapo] pagina {pag} error: {e}", flush=True)
            return []

    with ThreadPoolExecutor(4) as ex:  # 4 paginas a la vez, para no abusar
        paginas = list(ex.map(pagina, range(1, CFG.get("yapo_paginas", 5) + 1)))
    out = []
    for cards in paginas:
        for a in cards:
            txt = a.get_text(" ", strip=True)
            if "no disponible" in txt.lower():
                continue
            img = a.find("img")
            titulo = img.get("alt", "") if img else ""
            m = re.search(r"\$\s?([\d\.]+)", txt)
            if m and titulo:
                out.append(("Yapo", titulo[:120], num(m.group(1)), urllib.parse.urljoin("https://www.yapo.cl", a["href"])))
    return out


_pulga_cache = None


def pulga(q):
    """Pulga.cl (marketplace de usados con pago protegido): ultimas camaras publicadas."""
    global _pulga_cache
    if _pulga_cache is None:  # la pagina no filtra por texto: se descarga una vez y se reutiliza
        soup = BeautifulSoup(requests.get("https://pulga.cl/tecnologia/camaras", headers=HDR, timeout=20).text,
                             "html.parser")
        _pulga_cache = []
        for a in soup.select('a[href^="/product/"]'):
            partes = a.get_text(" | ", strip=True).split(" | ")
            precio = next((num(x) for x in partes if re.fullmatch(r"[\d\.]{4,}", x)), 0)
            titulo = max((x for x in partes if not re.fullmatch(r"[\d\.\$\s]+", x)), key=len, default="")
            if precio and titulo:
                _pulga_cache.append(("Pulga", titulo, precio, "https://pulga.cl" + a["href"]))
        _pulga_cache = list({x[3]: x for x in _pulga_cache}.values())
    palabras = [w for w in re.findall(r"\w{3,}", q.lower()) if w not in ("camara", "camaras", "fotografica", "digital")]
    if not palabras:
        return list(_pulga_cache)
    return [x for x in _pulga_cache if any(w in x[1].lower() for w in palabras)]


def solotodo(q):
    """Precios de tiendas (Falabella, Paris, Ripley, PC Factory, etc.) via API publica de SoloTodo."""
    out = []
    url = "https://publicapi.solotodo.com/products/browse/"
    params = {"search": q, "countries": 1, "exclude_refurbished": "false", "page_size": 50}
    r = requests.get(url, params=params, headers=HDR, timeout=20)
    if r.status_code != 200:
        return out
    for res in r.json().get("results", []):
        for e in res.get("product_entries", []):
            prod = e.get("product", {})
            precios = e.get("metadata", {}).get("prices_per_currency", [])
            if not precios:
                continue
            precio = int(float(precios[0].get("offer_price", 0)))
            link = f"https://www.solotodo.cl/products/{prod.get('id')}-{prod.get('slug', '')}"
            out.append(("Tiendas (SoloTodo)", prod.get("name", ""), precio, link))
    return out


# ---------------- Tiendas especializadas (pymes) ----------------
TIENDAS = CFG.get("tiendas", [
    {"nombre": "USED", "url": "https://www.used.cl", "plataforma": "jumpseller"},
    {"nombre": "HorizontalFoto", "url": "https://www.horizontalfoto.cl", "plataforma": "jumpseller"},
    {"nombre": "Apertura", "url": "https://apertura.cl", "plataforma": "jumpseller"},
    {"nombre": "Fotoclinic", "url": "https://fotoclinic.cl", "plataforma": "woocommerce"},
    {"nombre": "Emporio Fotográfico", "url": "https://emporiofotografico.cl", "plataforma": "woocommerce"},
    {"nombre": "Aufbau (ex Reifschneider)", "url": "https://aufbau.cl", "plataforma": "shopify"},
])
AGOTADO = re.compile(r"agotado|no disponible|sin stock", re.I)


def _jumpseller(t, q):
    out = []
    for pag in (1, 2):
        r = requests.get(f"{t['url']}/search", params={"q": q, "page": pag}, headers=HDR, timeout=20)
        cards = BeautifulSoup(r.text, "html.parser").select(".product-block")
        if not cards:
            break
        for c in cards:
            txt = c.get_text(" | ", strip=True)
            if AGOTADO.search(txt):
                continue
            partes = [p for p in txt.split(" | ") if "$" not in p and len(p) > 8]
            m = re.search(r"\$\s?([\d\.]+)", txt)
            a = c.find("a", href=True)
            if partes and m and a:
                titulo = max(partes, key=len)
                out.append((t["nombre"], titulo, num(m.group(1)), urllib.parse.urljoin(t["url"], a["href"])))
    return out


def _woocommerce(t, q):
    r = requests.get(f"{t['url']}/wp-json/wc/store/products",
                     params={"search": q, "per_page": 50, "stock_status": "instock"}, headers=HDR, timeout=20)
    r.raise_for_status()
    out = []
    for p in r.json():
        pr = p.get("prices", {})
        precio = int(pr.get("price", 0)) // (10 ** int(pr.get("currency_minor_unit", 0)))
        out.append((t["nombre"], BeautifulSoup(p["name"], "html.parser").get_text(), precio, p["permalink"]))
    return out


def _shopify(t, q):
    out = []
    r = requests.get(f"{t['url']}/search/suggest.json",
                     params={"q": q, "resources[type]": "product", "resources[limit]": 10}, headers=HDR, timeout=20)
    r.raise_for_status()
    for p in r.json().get("resources", {}).get("results", {}).get("products", []):
        if p.get("available") is False:
            continue
        out.append((t["nombre"], p["title"], int(float(p["price"])), urllib.parse.urljoin(t["url"], p["url"].split("?")[0])))
    return out


def tiendas(q):
    out = []
    for t in TIENDAS:
        try:
            out += {"jumpseller": _jumpseller, "woocommerce": _woocommerce, "shopify": _shopify}[t["plataforma"]](t, q)
        except Exception as e:
            print(f"   [{t['nombre']}] error: {e}")
    return out


_ebay_token = None


def ebay(q):
    """eBay Browse API (gratis, requiere app en developer.ebay.com). Precio = item + envio a Chile, en CLP."""
    global _ebay_token
    if "PEGAR" in CFG.get("ebay_client_id", "PEGAR"):
        return []
    if _ebay_token is None:
        r = requests.post("https://api.ebay.com/identity/v1/oauth2/token",
                          auth=(CFG["ebay_client_id"], CFG["ebay_client_secret"]),
                          data={"grant_type": "client_credentials",
                                "scope": "https://api.ebay.com/oauth/api_scope"}, timeout=20)
        r.raise_for_status()
        _ebay_token = r.json()["access_token"]
    usd = CFG.get("usd_clp", 950)
    r = requests.get("https://api.ebay.com/buy/browse/v1/item_summary/search",
                     params={"q": q.replace("camara", "camera").replace("fotografica", "").strip(),
                             "category_ids": "31388",  # Digital Cameras
                             "filter": f"price:[..{PRECIO_MAX / usd:.0f}],priceCurrency:USD,deliveryCountry:CL",
                             "limit": 50},
                     headers={"Authorization": f"Bearer {_ebay_token}",
                              "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
                              "X-EBAY-C-ENDUSERCTX": "contextualLocation=country=CL"}, timeout=20)
    r.raise_for_status()
    out = []
    for it in r.json().get("itemSummaries", []):
        envio = 0
        for s in it.get("shippingOptions", []):
            envio = float(s.get("shippingCost", {}).get("value", 0))
            break
        total = (float(it["price"]["value"]) + envio) * usd
        # eBay ya filtra por categoria de camaras: forzamos "camara" para pasar el filtro
        out.append(("eBay (con envio)", it["title"], int(total), it["itemWebUrl"]))
    return out


FUENTES = [mercadolibre, yapo, pulga, tiendas, ebay]  # solotodo no tiene categoria de camaras fotograficas


# ---------------- WhatsApp (CallMeBot) ----------------
def whatsapp(texto):
    r = requests.get("https://api.callmebot.com/whatsapp.php",
                     params={"phone": CFG["telefono"], "text": texto, "apikey": CFG["apikey"]}, timeout=30)
    print("WhatsApp:", r.status_code)
    time.sleep(3)  # CallMeBot limita frecuencia


# ---------------- Main ----------------
def main(prueba=False):
    db = sqlite3.connect(os.path.join(BASE, "vistos.db"))
    db.execute("CREATE TABLE IF NOT EXISTS vistos (url TEXT PRIMARY KEY, precio INT)")
    nuevos = {}
    for f in FUENTES:
        for q in BUSQUEDAS:
            try:
                items = f(q)
            except Exception as e:
                print(f"[{f.__name__}] error en '{q}': {e}")
                continue
            if items:
                print(f"[{f.__name__}] '{q}': {len(items)} resultados", flush=True)
                time.sleep(1.5)
            for fuente, titulo, precio, url in items:
                ok = es_camara(titulo, precio) or (fuente.startswith("eBay") and PRECIO_MIN <= precio <= PRECIO_MAX
                                                   and not EXCLUIR.search(titulo))
                if ok:
                    nuevos[url] = (fuente, titulo, precio, url)
    enviar, cambios = [], []
    for url, it in nuevos.items():
        row = db.execute("SELECT precio FROM vistos WHERE url=?", (url,)).fetchone()
        if row is None:  # publicacion nunca enviada
            enviar.append(it)
        elif row[0] != it[2]:  # ya avisada, pero cambio de precio
            cambios.append(it + (row[0],))
        else:
            continue
        db.execute("INSERT OR REPLACE INTO vistos VALUES (?,?)", (url, it[2]))
    if not prueba:  # en modo prueba no se marcan como vistos
        db.commit()
    enviar.sort(key=lambda x: x[2])
    cambios.sort(key=lambda x: x[2] - x[4])  # primero las bajas mas grandes
    print(f"Encontradas {len(nuevos)} camaras, {len(enviar)} nuevas, {len(cambios)} cambios de precio")
    for it in enviar:
        print(f"  NUEVA ${it[2]:,} | {it[0]} | {it[1]} | {it[3]}")
    for it in cambios:
        print(f"  PRECIO ${it[4]:,} -> ${it[2]:,} | {it[0]} | {it[1]} | {it[3]}")
    if prueba:
        return
    clp = lambda n: f"${n:,}".replace(",", ".")
    # agrupa en mensajes de 5 para no saturar
    for i in range(0, len(enviar), 5):
        msg = "📷 *Camaras nuevas*\n\n" + "\n\n".join(
            f"*{clp(p)}* - {t}\n{fu}\n{u}" for fu, t, p, u in enviar[i:i + 5])
        whatsapp(msg)
    for i in range(0, len(cambios), 5):
        msg = "💲 *Cambios de precio*\n\n" + "\n\n".join(
            f"{'🔻' if p < old else '🔺'} {clp(old)} → *{clp(p)}* - {t}\n{fu}\n{u}"
            for fu, t, p, u, old in cambios[i:i + 5])
        whatsapp(msg)


if __name__ == "__main__":
    main(prueba="--prueba" in sys.argv)
