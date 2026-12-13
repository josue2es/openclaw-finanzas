"""Safety-net tests for tecnologia.py provider detection, naming fallback, and palette."""

import pytest

from tecnologia import (
    CAT_HOSTING,
    CAT_IA_API,
    CAT_IA_SUSCRIPCIONES,
    CAT_SOFTWARE,
    CAT_TTS,
    CAT_VOZ,
    TECH_CATEGORIAS,
    color_categoria_tech,
    detectar_proveedor,
    nombre_proveedor,
)


@pytest.mark.parametrize(
    "text,expected",
    [
        # Precedence: specific subscription before general API rule
        ("OPENAI *CHATGPT SUBSCR", ("OpenAI", CAT_IA_SUSCRIPCIONES)),
        ("OPENAI *API USAGE", ("OpenAI", CAT_IA_API)),
        ("CLAUDE.AI SUBSCRIPTION", ("Anthropic", CAT_IA_SUSCRIPCIONES)),
        ("Claude Pro Plan", ("Anthropic", CAT_IA_SUSCRIPCIONES)),
        ("ANTHROPIC API CREDITS", ("Anthropic", CAT_IA_API)),
        ("Pago Claude mensual", ("Anthropic", CAT_IA_SUSCRIPCIONES)),
        ("GITHUB COPILOT MONTHLY", ("GitHub Copilot", CAT_IA_SUSCRIPCIONES)),
        ("GITHUB INC SAN FRANCISCO", ("GitHub", CAT_SOFTWARE)),
        ("Z.AI CODING PLAN", ("Z.ai (GLM)", CAT_IA_SUSCRIPCIONES)),
        ("Z.AI API CREDITS", ("Z.ai (GLM)", CAT_IA_API)),
        ("KIMI PRO PLAN", ("Kimi (Moonshot AI)", CAT_IA_SUSCRIPCIONES)),
        ("MOONSHOT AI TOKENS", ("Kimi (Moonshot AI)", CAT_IA_API)),
        # Subscriptions
        ("PERPLEXITY AI PRO", ("Perplexity", CAT_IA_SUSCRIPCIONES)),
        ("MIDJOURNEY INC", ("Midjourney", CAT_IA_SUSCRIPCIONES)),
        ("CURSOR, AI POWERED IDE", ("Cursor", CAT_IA_SUSCRIPCIONES)),
        ("ANYSPHERE INC", ("Cursor", CAT_IA_SUSCRIPCIONES)),
        ("CODEIUM WINDSURF", ("Windsurf", CAT_IA_SUSCRIPCIONES)),
        ("X.AI GROK", ("xAI", CAT_IA_SUSCRIPCIONES)),
        ("Google One AI Premium", ("Google Gemini", CAT_IA_SUSCRIPCIONES)),
        # APIs
        ("OPENROUTER.AI", ("OpenRouter", CAT_IA_API)),
        ("DEEPSEEK PLATFORM", ("DeepSeek", CAT_IA_API)),
        ("GROQ CLOUD", ("Groq", CAT_IA_API)),
        ("TOGETHER.AI COMPUTE", ("Together AI", CAT_IA_API)),
        ("FAL.AI INFERENCE", ("fal.ai", CAT_IA_API)),
        ("FIRECRAWL DEV", ("Firecrawl", CAT_IA_API)),
        # Voice & telephony
        ("TWILIO INC", ("Twilio", CAT_VOZ)),
        ("VAPI VOICE", ("Vapi", CAT_VOZ)),
        ("DEEPGRAM INC", ("Deepgram", CAT_VOZ)),
        ("LIVEKIT CLOUD", ("LiveKit", CAT_VOZ)),
        # TTS & audio
        ("ELEVENLABS.IO", ("ElevenLabs", CAT_TTS)),
        ("XI LABS VOICE", ("ElevenLabs", CAT_TTS)),
        ("CARTESIA AI", ("Cartesia", CAT_TTS)),
        ("SUNO MUSIC", ("Suno", CAT_TTS)),
        # Hosting & cloud
        ("HETZNER ONLINE GMBH", ("Hetzner", CAT_HOSTING)),
        ("DIGITALOCEAN.COM", ("DigitalOcean", CAT_HOSTING)),
        ("AWS CLOUD SERVICES", ("AWS", CAT_HOSTING)),
        ("GOOGLE *CLOUD PLATFORM", ("Google Cloud", CAT_HOSTING)),
        ("CLOUDFLARE INC", ("Cloudflare", CAT_HOSTING)),
        ("VERCEL PRO", ("Vercel", CAT_HOSTING)),
        ("SUPABASE INC", ("Supabase", CAT_HOSTING)),
        ("NAMECHEAP.COM", ("Namecheap", CAT_HOSTING)),
        # Software & tools
        ("NOTION LABS", ("Notion", CAT_SOFTWARE)),
        ("FIGMA INC", ("Figma", CAT_SOFTWARE)),
        ("N8N CLOUD", ("n8n", CAT_SOFTWARE)),
        ("1PASSWORD", ("1Password", CAT_SOFTWARE)),
        ("TAILSCALE INC", ("Tailscale", CAT_SOFTWARE)),
        ("BRAVE SEARCH API", ("Brave Search", CAT_SOFTWARE)),
        # Non-matches & word boundaries
        ("SUPER SELECTOS SANTA ANA", None),
        ("PRECURSOR DE SALUD", None),   # must NOT match \bcursor\b
        ("CLAWS AND PAWS VET", None),   # must NOT match \baws\b
        ("RESTAURANTE SLACKERS", None), # must NOT match \bslack\b
        ("", None),
        (None, None),
    ],
)
def test_detectar_proveedor(text, expected):
    assert detectar_proveedor(text) == expected


def test_nombre_proveedor_fallback_and_truncation():
    assert nombre_proveedor("OPENAI *CHATGPT SUBSCR") == "OpenAI"
    assert nombre_proveedor("Mi VPS local — factura 12") == "Mi VPS local"
    assert nombre_proveedor("Proveedor X - cobro mensual") == "Proveedor X"
    assert nombre_proveedor("Servicio Y · 2026-11") == "Servicio Y"
    assert nombre_proveedor("ACME*CLOUD*EXTRA") == "ACME"
    assert nombre_proveedor("ProveedorMuyLargoDeInfraestructuraCloud") == "ProveedorMuyLargoDeInfraestr…"
    assert nombre_proveedor("   ") == "Sin descripción"
    assert nombre_proveedor(None) == "Sin descripción"


def test_color_categoria_tech():
    light_colors = [color_categoria_tech(cat, dark=False) for cat in TECH_CATEGORIAS]
    dark_colors = [color_categoria_tech(cat, dark=True) for cat in TECH_CATEGORIAS]
    assert len(set(light_colors)) == len(TECH_CATEGORIAS)
    assert len(set(dark_colors)) == len(TECH_CATEGORIAS)
    assert color_categoria_tech("Dominios", dark=False) == "#8a8f98"
    assert color_categoria_tech("Dominios", dark=True) == "#7d838c"
