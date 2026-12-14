# Bot de cámaras

Bot de Telegram que busca cámaras fotográficas baratas en Chile y avisa novedades.

**Fuentes:** Yapo, Pulga, tiendas especializadas (USED, HorizontalFoto, Apertura, Fotoclinic, Emporio Fotográfico, Aufbau), MercadoLibre y eBay (APIs oficiales, opcionales).

**Qué hace:**
- Búsquedas por chat en lenguaje normal ("canon compacta bajo 50 lucas"), una foto por cámara. La IA (Groq) entiende el pedido y revisa cada resultado.
- Alertas por usuario ("avísame si aparece una instax bajo 60 mil"): avisa cámaras nuevas, bajas de precio y joyitas.

## GitHub Actions
- `chat.yml`: atiende Telegram cada 5 min.
- `bot.yml`: revisa las alertas cada hora. Las alertas se guardan en `alertas.db`.

Secrets (Settings → Secrets and variables → Actions):

| Secret | Valor |
|---|---|
| `TELEGRAM_TOKEN` | token de @BotFather |
| `GROQ_API_KEY` | clave de console.groq.com |
| `ML_CLIENT_ID` / `ML_CLIENT_SECRET` | app de developers.mercadolibre.cl (opcional) |
| `EBAY_CLIENT_ID` / `EBAY_CLIENT_SECRET` | claves de developer.ebay.com (opcional) |

## Local
Crear `config.json` (no se sube) y ejecutar `python chat.py`. Prueba sin Telegram: `python chat.py "instax usada"`.