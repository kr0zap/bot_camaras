# Bot de cámaras

Bot personal que busca cámaras fotográficas baratas en Chile (hasta $70.000) y avisa por WhatsApp (CallMeBot).

**Fuentes:** MercadoLibre (API oficial), Yapo, tiendas especializadas (USED, HorizontalFoto, Apertura, Fotoclinic, Aufbau) y eBay (API oficial, precio con envío a Chile).

**Avisos:** cámaras nuevas y cambios de precio de cámaras ya avisadas. Nunca repite una publicación con el mismo precio.

## GitHub Actions
Corre cada hora (`.github/workflows/bot.yml`) y guarda en `vistos.db` lo ya avisado.

Secrets necesarios (Settings → Secrets and variables → Actions):

| Secret | Valor |
|---|---|
| `TELEFONO` | número que recibe los avisos, ej. `569XXXXXXXX` |
| `APIKEY` | apikey de CallMeBot |
| `ML_CLIENT_ID` / `ML_CLIENT_SECRET` | app de developers.mercadolibre.cl (opcional) |
| `EBAY_CLIENT_ID` / `EBAY_CLIENT_SECRET` | claves de developer.ebay.com (opcional) |

## Local
Crear `config.json` (no se sube al repo) y ejecutar `python bot.py --prueba` para ver resultados sin enviar.
