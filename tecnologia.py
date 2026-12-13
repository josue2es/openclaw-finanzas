"""Tecnología & IA — categorías, colores y detección de proveedores.

Módulo sin dependencias (solo `re`) para que lo puedan importar tanto el dashboard
como los scripts standalone (`sync_correos.py`, `cli.py`).

Idea general:
- Las categorías de este módulo pertenecen al grupo TECH_GRUPO (columna
  `categorias.grupo`). Todo lo que esté en ese grupo se muestra en la pestaña
  "Tecnología & IA" del dashboard.
- `detectar_proveedor()` reconoce al proveedor a partir del texto de la
  transacción (descripción / comercio del estado de cuenta) y sugiere la
  categoría correcta. Se usa para auto-categorizar correos nuevos y para sugerir
  reclasificaciones del historial.
"""

import re
from functools import lru_cache

TECH_GRUPO = "Tecnología & IA"

# Orden FIJO: define también el color de cada categoría en las gráficas
# (el color sigue a la categoría, nunca a su posición en un ranking).
CAT_IA_SUSCRIPCIONES = "IA - Suscripciones"
CAT_IA_API = "IA - API"
CAT_HOSTING = "Hosting & Infraestructura"
CAT_VOZ = "Voz & Telefonía"
CAT_TTS = "TTS & Audio IA"
CAT_SOFTWARE = "Software & Herramientas"

TECH_CATEGORIAS = [
    CAT_IA_SUSCRIPCIONES,
    CAT_IA_API,
    CAT_HOSTING,
    CAT_VOZ,
    CAT_TTS,
    CAT_SOFTWARE,
]

# Paleta categórica validada (colorblind-safe en pares adyacentes) — claro / oscuro.
_TECH_COLORS_LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
_TECH_COLORS_DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23"]
_OTHER_COLOR_LIGHT = "#8a8f98"
_OTHER_COLOR_DARK = "#7d838c"


def color_categoria_tech(categoria: str, dark: bool = False) -> str:
    """Color fijo por categoría tech; las categorías personalizadas del grupo usan gris."""
    palette = _TECH_COLORS_DARK if dark else _TECH_COLORS_LIGHT
    if categoria in TECH_CATEGORIAS:
        return palette[TECH_CATEGORIAS.index(categoria)]
    return _OTHER_COLOR_DARK if dark else _OTHER_COLOR_LIGHT


# Reglas (patrón regex, proveedor, categoría sugerida). La PRIMERA que coincide gana,
# por eso las más específicas van antes (ej. "chatgpt" antes que "openai").
_REGLAS: list[tuple[str, str, str]] = [
    # ── IA: suscripciones mensuales ─────────────────────────────────────────
    (r"chatgpt", "OpenAI", CAT_IA_SUSCRIPCIONES),
    (r"claude\.ai|claude\s*(?:pro|max|team|sub)\b", "Anthropic", CAT_IA_SUSCRIPCIONES),
    (r"github\s*copilot|\bcopilot\b", "GitHub Copilot", CAT_IA_SUSCRIPCIONES),
    (r"perplexity", "Perplexity", CAT_IA_SUSCRIPCIONES),
    (r"midjourney", "Midjourney", CAT_IA_SUSCRIPCIONES),
    (r"\bcursor\b|anysphere", "Cursor", CAT_IA_SUSCRIPCIONES),
    (r"windsurf|codeium", "Windsurf", CAT_IA_SUSCRIPCIONES),
    (r"\bgrok\b|\bx\.ai\b|\bxai\b", "xAI", CAT_IA_SUSCRIPCIONES),
    (r"gemini|google\s*(?:one\s*)?ai\b", "Google Gemini", CAT_IA_SUSCRIPCIONES),
    (r"(?:z\.ai|zhipu|glm).*(?:plan|sub|pro|coding)", "Z.ai (GLM)", CAT_IA_SUSCRIPCIONES),
    (r"(?:\bkimi\b|moonshot).*(?:sub|pro|plus|membership|plan)", "Kimi (Moonshot AI)", CAT_IA_SUSCRIPCIONES),
    (r"poe\.com", "Poe", CAT_IA_SUSCRIPCIONES),
    (r"\bkagi\b", "Kagi", CAT_IA_SUSCRIPCIONES),
    # ── IA: consumo por API ─────────────────────────────────────────────────
    (r"openai", "OpenAI", CAT_IA_API),
    (r"anthropic", "Anthropic", CAT_IA_API),
    (r"\bclaude\b", "Anthropic", CAT_IA_SUSCRIPCIONES),
    (r"openrouter", "OpenRouter", CAT_IA_API),
    (r"\bz\.ai\b|\bglm\b|zhipu|bigmodel", "Z.ai (GLM)", CAT_IA_API),
    (r"\bkimi\b|moonshot", "Kimi (Moonshot AI)", CAT_IA_API),
    (r"xiaomi\s*mimo|\bmimo\b", "Xiaomi MiMo", CAT_IA_API),
    (r"google\s*api|\bapi\s*google\b|generativelanguage|ai\s*studio", "Google AI API", CAT_IA_API),
    (r"\bminimax\b|minimaxi", "MiniMax", CAT_IA_API),
    (r"\bqwen\b|dashscope|modelstudio", "Alibaba Qwen", CAT_IA_API),
    (r"mistral", "Mistral AI", CAT_IA_API),
    (r"\bgroq\b", "Groq", CAT_IA_API),
    (r"together\.ai|together\s*ai|togethercomputer", "Together AI", CAT_IA_API),
    (r"replicate", "Replicate", CAT_IA_API),
    (r"deepseek", "DeepSeek", CAT_IA_API),
    (r"hugging\s*face", "Hugging Face", CAT_IA_API),
    (r"fireworks\.ai|fireworks\s*ai", "Fireworks AI", CAT_IA_API),
    (r"\bcohere\b", "Cohere", CAT_IA_API),
    (r"fal\.ai", "fal.ai", CAT_IA_API),
    (r"\bcerebras\b", "Cerebras", CAT_IA_API),
    (r"sambanova", "SambaNova", CAT_IA_API),
    (r"\bnovita\b", "Novita AI", CAT_IA_API),
    (r"\bbaseten\b", "Baseten", CAT_IA_API),
    (r"siliconflow", "SiliconFlow", CAT_IA_API),
    (r"\bchutes\.ai\b", "Chutes", CAT_IA_API),
    (r"nous\s*research|nousresearch", "Nous Research", CAT_IA_API),
    (r"\bvalyu\b", "Valyu", CAT_IA_API),
    (r"\btavily\b", "Tavily", CAT_IA_API),
    (r"\bexa\.ai\b", "Exa", CAT_IA_API),
    (r"firecrawl", "Firecrawl", CAT_IA_API),
    # ── Voz / telefonía / speech-to-text ────────────────────────────────────
    (r"twilio", "Twilio", CAT_VOZ),
    (r"\bvapi\b", "Vapi", CAT_VOZ),
    (r"retell", "Retell AI", CAT_VOZ),
    (r"telnyx", "Telnyx", CAT_VOZ),
    (r"bland\.ai|bland\s*ai", "Bland AI", CAT_VOZ),
    (r"vonage|nexmo", "Vonage", CAT_VOZ),
    (r"plivo", "Plivo", CAT_VOZ),
    (r"deepgram", "Deepgram", CAT_VOZ),
    (r"assembly\s*ai", "AssemblyAI", CAT_VOZ),
    (r"livekit", "LiveKit", CAT_VOZ),
    # ── Text-to-speech / audio IA ───────────────────────────────────────────
    (r"eleven\s*labs|xi\s*labs", "ElevenLabs", CAT_TTS),
    (r"cartesia", "Cartesia", CAT_TTS),
    (r"play\.ht|playht", "PlayHT", CAT_TTS),
    (r"resemble", "Resemble AI", CAT_TTS),
    (r"murf", "Murf AI", CAT_TTS),
    (r"\blmnt\b", "LMNT", CAT_TTS),
    (r"wellsaid", "WellSaid Labs", CAT_TTS),
    (r"speechify", "Speechify", CAT_TTS),
    (r"\bsuno\b", "Suno", CAT_TTS),
    # ── Hosting, cloud, dominios ────────────────────────────────────────────
    (r"hetzner", "Hetzner", CAT_HOSTING),
    (r"digital\s*ocean", "DigitalOcean", CAT_HOSTING),
    (r"linode|akamai", "Linode", CAT_HOSTING),
    (r"vultr", "Vultr", CAT_HOSTING),
    (r"contabo", "Contabo", CAT_HOSTING),
    (r"\bovh", "OVHcloud", CAT_HOSTING),
    (r"hostinger", "Hostinger", CAT_HOSTING),
    (r"\baws\b|amazon\s*web\s*services", "AWS", CAT_HOSTING),
    (r"google\s*\*?\s*cloud|\bgcp\b", "Google Cloud", CAT_HOSTING),
    (r"\bazure\b", "Microsoft Azure", CAT_HOSTING),
    (r"cloudflare", "Cloudflare", CAT_HOSTING),
    (r"vercel", "Vercel", CAT_HOSTING),
    (r"netlify", "Netlify", CAT_HOSTING),
    (r"render\.com", "Render", CAT_HOSTING),
    (r"railway", "Railway", CAT_HOSTING),
    (r"fly\.io", "Fly.io", CAT_HOSTING),
    (r"heroku", "Heroku", CAT_HOSTING),
    (r"supabase", "Supabase", CAT_HOSTING),
    (r"runpod", "RunPod", CAT_HOSTING),
    (r"vast\.ai", "Vast.ai", CAT_HOSTING),
    (r"lambda\s*labs", "Lambda Labs", CAT_HOSTING),
    (r"modal\s*labs|modal\.com", "Modal", CAT_HOSTING),
    (r"namecheap", "Namecheap", CAT_HOSTING),
    (r"godaddy", "GoDaddy", CAT_HOSTING),
    (r"porkbun", "Porkbun", CAT_HOSTING),
    (r"hostgator", "HostGator", CAT_HOSTING),
    (r"bluehost", "Bluehost", CAT_HOSTING),
    (r"siteground", "SiteGround", CAT_HOSTING),
    # ── Software & herramientas ─────────────────────────────────────────────
    (r"github", "GitHub", CAT_SOFTWARE),
    (r"notion", "Notion", CAT_SOFTWARE),
    (r"figma", "Figma", CAT_SOFTWARE),
    (r"\bn8n\b", "n8n", CAT_SOFTWARE),
    (r"zapier", "Zapier", CAT_SOFTWARE),
    (r"make\.com", "Make", CAT_SOFTWARE),
    (r"1password", "1Password", CAT_SOFTWARE),
    (r"bitwarden", "Bitwarden", CAT_SOFTWARE),
    (r"jetbrains", "JetBrains", CAT_SOFTWARE),
    (r"docker", "Docker", CAT_SOFTWARE),
    (r"postman", "Postman", CAT_SOFTWARE),
    (r"google\s*workspace|gsuite", "Google Workspace", CAT_SOFTWARE),
    (r"microsoft\s*365|office\s*365", "Microsoft 365", CAT_SOFTWARE),
    (r"dropbox", "Dropbox", CAT_SOFTWARE),
    (r"\bslack\b", "Slack", CAT_SOFTWARE),
    (r"linear\.app", "Linear", CAT_SOFTWARE),
    (r"tailscale", "Tailscale", CAT_SOFTWARE),
    (r"\bapify\b", "Apify", CAT_SOFTWARE),
    (r"brave\s*(?:search\s*)?api", "Brave Search", CAT_SOFTWARE),
    (r"api[- ]?sports", "API-Sports", CAT_SOFTWARE),
    (r"\btermius\b", "Termius", CAT_SOFTWARE),
    (r"\bobsidian\b", "Obsidian", CAT_SOFTWARE),
]

_REGLAS_COMPILADAS = [(re.compile(p, re.IGNORECASE), prov, cat) for p, prov, cat in _REGLAS]
# Combined pre-filter rejects non-tech descriptions in one C scan while preserving
# first-rule-wins priority via the ordered loop below (avoiding leftmost-match drift).
_ANY_RULE_RE = re.compile("|".join(f"(?:{p})" for p, _, _ in _REGLAS), re.IGNORECASE)


@lru_cache(maxsize=2048)
def detectar_proveedor(texto: str | None) -> tuple[str, str] | None:
    """Devuelve (proveedor, categoría sugerida) si el texto menciona un proveedor tech conocido."""
    if not texto or _ANY_RULE_RE.search(texto) is None:
        return None
    for patron, proveedor, categoria in _REGLAS_COMPILADAS:
        if patron.search(texto):
            return proveedor, categoria
    return None


def nombre_proveedor(descripcion: str | None) -> str:
    """Nombre de proveedor para mostrar: el detectado o, si no, el inicio de la descripción.

    El fallback permite ver proveedores que el usuario categorizó a mano aunque no estén
    en las reglas (ej. "Mi VPS local — factura 12" → "Mi VPS local").
    """
    det = detectar_proveedor(descripcion)
    if det:
        return det[0]
    texto = (descripcion or "").strip()
    if not texto:
        return "Sin descripción"
    for sep in (" — ", " - ", " · ", "*", "|"):
        if sep in texto:
            texto = texto.split(sep, 1)[0].strip()
    return (texto[:28].rstrip() + "…") if len(texto) > 28 else texto
