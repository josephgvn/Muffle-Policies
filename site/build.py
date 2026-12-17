#!/usr/bin/env python3
"""Builds the Muffle website: one copy into this repository's root (served at muffle.spendryapp.com) and one
into ~/Developer/Muffle-Site (served at muffleapp.com). Both are GitHub Pages sites with the same pages.

    python3 site/build.py            both copies
    python3 site/build.py old|new    one of them

Content lives in site/content/<lang>.json (English is the fallback for anything missing),
images in assets/img/<lang>/. Every page gets canonical and hreflang links, Open Graph tags
and JSON-LD; sitemap.xml and robots.txt are regenerated each time.
"""
import copy
import datetime
import glob
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
# Two addresses serve the same pages, from two GitHub Pages repositories built out of this one source:
#   NEW_BASE  Muffle's own domain. The home page, support, privacy and the pages about the app live here.
#   OLD_BASE  where the site started. The guides rank in search there, so they keep that address for now.
# Every page names exactly one of the two as its canonical address, and search engines index it there.
NEW_BASE = "https://muffleapp.com"
OLD_BASE = "https://muffle.spendryapp.com"
# Paths whose canonical address is still on the old host. Empty this tuple to move them to the new one
# (and then redirect the old addresses and tell Search Console; see site/README.md).
OLD_CANONICAL = ("guides/",)
# name: (the address this copy is served at, the folder of its repository)
TARGETS = {"old": (OLD_BASE, ROOT), "new": (NEW_BASE, os.path.expanduser("~/Developer/Muffle-Site"))}
# Bing Webmaster Tools confirms that a site belongs to the Muffle account there by reading this tag on the
# English home page (meta tag method). Public by design, like the Google verification file.
BING_SITE_VERIFICATION = "B3BCA2357834263A43302B36640A0635"
TARGET = "old"  # the copy this run writes: build.py sets it for each target in turn
OUT = ROOT


def base_for(path):
    """The canonical host of the page at this path (the path without its language prefix)."""
    return OLD_BASE if path.startswith(OLD_CANONICAL) else NEW_BASE
APP_STORE_URL = "https://apps.apple.com/app/muffle-mic-mute-button/id6817455178"
# App Analytics campaign links (App Store Connect > Analytics > Acquisition > Campaigns). The buttons on the site carry
# them, so App Store Connect shows how many page views, downloads and sales the site brings, in any browser.
# The provider token is the one Apple's own link generator gives for this account; "ct" is the campaign name.
CAMPAIGN_PROVIDER = "128270734"
SUPPORT_EMAIL = "hello@spendryapp.com"
# The unlock price in the United States, for llms.txt. Change it here if the price changes.
PRICE_US = "US$9.99"
# Spendry, the budget app from the same developer: the footer links to its home page and two free
# calculators in the visitor's language (texts taken from spendryapp.com's own translations).
SPENDRY_LINKS = json.load(open(os.path.join(SITE, "spendry_links.json"), encoding="utf-8"))
# Cloudflare Web Analytics site token. The beacon counts visits without cookies; the privacy page says so.
WEB_ANALYTICS_TOKEN = "cf5fc12b7de143a4b77c64f10462a98d"

# code: (native name, Open Graph locale, text direction)
LANGS = {
    "en": ("English", "en_US", "ltr"),
    "ar": ("العربية", "ar_AR", "rtl"),
    "ca": ("Català", "ca_ES", "ltr"),
    "cs": ("Čeština", "cs_CZ", "ltr"),
    "da": ("Dansk", "da_DK", "ltr"),
    "de": ("Deutsch", "de_DE", "ltr"),
    "el": ("Ελληνικά", "el_GR", "ltr"),
    "es": ("Español", "es_ES", "ltr"),
    "fi": ("Suomi", "fi_FI", "ltr"),
    "fr": ("Français", "fr_FR", "ltr"),
    "he": ("עברית", "he_IL", "rtl"),
    "hi": ("हिन्दी", "hi_IN", "ltr"),
    "hr": ("Hrvatski", "hr_HR", "ltr"),
    "hu": ("Magyar", "hu_HU", "ltr"),
    "id": ("Bahasa Indonesia", "id_ID", "ltr"),
    "it": ("Italiano", "it_IT", "ltr"),
    "ja": ("日本語", "ja_JP", "ltr"),
    "ko": ("한국어", "ko_KR", "ltr"),
    "ms": ("Bahasa Melayu", "ms_MY", "ltr"),
    "nb": ("Norsk bokmål", "nb_NO", "ltr"),
    "nl": ("Nederlands", "nl_NL", "ltr"),
    "pl": ("Polski", "pl_PL", "ltr"),
    "pt-BR": ("Português (Brasil)", "pt_BR", "ltr"),
    "pt-PT": ("Português (Portugal)", "pt_PT", "ltr"),
    "ro": ("Română", "ro_RO", "ltr"),
    "ru": ("Русский", "ru_RU", "ltr"),
    "sk": ("Slovenčina", "sk_SK", "ltr"),
    "sv": ("Svenska", "sv_SE", "ltr"),
    "th": ("ไทย", "th_TH", "ltr"),
    "tr": ("Türkçe", "tr_TR", "ltr"),
    "uk": ("Українська", "uk_UA", "ltr"),
    "vi": ("Tiếng Việt", "vi_VN", "ltr"),
    "zh-Hans": ("简体中文", "zh_CN", "ltr"),
    "zh-Hant": ("繁體中文", "zh_TW", "ltr"),
}

e = html.escape


# Parts of a guide that a language shows only once it has its own translation, never as English text.
OWN_ONLY = ("native",)
# Pages that exist only in the languages that have their own text for them: (key in the content file, path).
EXTRA_PAGES = (("compare", "mac-mic-mute-apps/"), ("about", "about/"))
# path -> the languages that page exists in. Pages that are not listed exist in every language. load_content() fills it.
PAGE_LANGS = {}


def prefix(lang):
    return "" if lang == "en" else lang.lower() + "/"


def page_languages(path, languages):
    """The languages the page at this path exists in."""
    only = PAGE_LANGS.get(path)
    return languages if only is None else [code for code in languages if code in only]


def merge(base, over):
    """Deep merge: translated values replace English ones, missing keys fall back to English."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        elif isinstance(value, list) and key == "guides" and isinstance(out.get(key), list):
            by_slug = {g["slug"]: g for g in value if isinstance(g, dict) and "slug" in g}
            guides = []
            for g in out[key]:
                own = by_slug.get(g["slug"], {})
                merged = merge(g, own)
                for part in OWN_ONLY:
                    if part in merged and part not in own:
                        del merged[part]
                guides.append(merged)
            out[key] = guides
        else:
            out[key] = value
    return out


def load_content():
    english = json.load(open(os.path.join(SITE, "content", "en.json")))
    content, own_keys = {}, {}
    for lang in LANGS:
        path = os.path.join(SITE, "content", f"{lang}.json")
        if lang == "en":
            content[lang], own_keys[lang] = english, set(english)
        elif os.path.exists(path):
            own = json.load(open(path))
            content[lang], own_keys[lang] = merge(english, own), set(own)
    for key, path in EXTRA_PAGES:
        PAGE_LANGS[path] = [lang for lang in content if key in own_keys[lang]]
    return content


# The "last modified" date of every page, its structured data and the sitemaps. A build that changes no content
# can keep the previous date (MUFFLE_BUILD_DATE=YYYY-MM-DD), so search engines are not told that every page changed.
BUILD_DATE = os.environ.get("MUFFLE_BUILD_DATE") or datetime.date.today().isoformat()


def asset_version():
    """Changes whenever the stylesheet, script or logo changes, so browsers never keep an old copy."""
    digest = hashlib.sha1()
    for name in ("site.css", "site.js", "icon-64.png", "icon-180.png", "icon-192.png"):
        with open(os.path.join(ROOT, "assets", name), "rb") as f:
            digest.update(f.read())
    return digest.hexdigest()[:10]


def image(lang, name, ext="webp"):
    """The picture in the page's language, or the English one when that language has none."""
    localized = os.path.join(ROOT, "assets", "img", lang, f"{name}.{ext}")
    return f"assets/img/{lang if os.path.exists(localized) else 'en'}/{name}.{ext}"


def image_size(path):
    """Width and height in CSS pixels (pictures are drawn at 2x)."""
    try:
        from PIL import Image
        with Image.open(os.path.join(ROOT, path)) as im:
            return im.width // 2, im.height // 2
    except (ImportError, OSError):
        return None, None


def to_webp(png):
    """Lossless, so every pixel is the app's own: lossy WebP halves the color resolution and softens colored edges
    and text. For these flat interface pictures it is about as small as lossy quality 90."""
    from PIL import Image
    try:
        Image.open(png).save(png[:-4] + ".webp", "WEBP", lossless=True, quality=80, method=4)
    except OSError as error:   # still being written by the renderer: the next build converts it
        return f"skipped {os.path.relpath(png, ROOT)}: {error}"
    return None


def make_webp():
    """Turns the renderer's PNGs into the WebPs the site serves (about a fifth of the size). The PNGs stay out of
    git (.gitignore); every browser that runs these pages shows WebP. og.png stays a PNG for link previews."""
    import concurrent.futures
    todo = []
    for png in glob.glob(os.path.join(ROOT, "assets", "img", "*", "*.png")):
        webp = png[:-4] + ".webp"
        if not png.endswith("og.png") and (not os.path.exists(webp) or os.path.getmtime(webp) < os.path.getmtime(png)):
            todo.append(png)
    with concurrent.futures.ProcessPoolExecutor() as pool:
        for note in pool.map(to_webp, todo):
            if note:
                print(note)


ASSET_VERSION = ""


def theme_picture(lang, base, alt, cls="", lazy=True, priority=False):
    """<picture> that follows the visitor's light or dark mode: base-light / base-dark."""
    light = image(lang, f"{base}-light")
    dark = image(lang, f"{base}-dark")
    width, height = image_size(light)
    size = f' width="{width}" height="{height}"' if width else ""
    loading = ' fetchpriority="high" decoding="async"' if priority else (' loading="lazy" decoding="async"' if lazy else ' decoding="async"')
    klass = f' class="{cls}"' if cls else ""
    return (f'<picture{klass}><source media="(prefers-color-scheme: dark)" srcset="{{REL}}{dark}">'
            f'<img src="{{REL}}{light}" alt="{e(alt)}"{size}{loading}></picture>')


def panel_layout(lang):
    """Where each part of the rendered panel sits (points), written by the app's site image renderer."""
    for code in (lang, "en"):
        path = os.path.join(ROOT, "assets", "img", code, "ui-panel.json")
        if os.path.exists(path):
            return json.load(open(path))
    raise SystemExit("assets/img/en/ui-panel.json is missing: run Tools/site_images.sh in the app repo")


# Line icons drawn for this site, 24 x 24, stroked with the text color.
ICONS = {
    "lock": '<rect x="4.5" y="10.5" width="15" height="10.5" rx="2.8"/><path d="M8 10.5V7.8a4 4 0 0 1 8 0v2.7"/>',
    "arrow": '<path d="M9 5l7 7-7 7"/>',
}


def icon(name, cls="ico"):
    return (f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>')


def badge_ratio(lang):
    """Width over height of Apple's Mac App Store badge in this language (assets/badge, from Apple's marketing tools)."""
    with open(os.path.join(ROOT, "assets", "badge", f"{lang}.svg")) as f:
        _, _, width, height = map(float, re.search(r'viewBox="([^"]+)"', f.read()).group(1).split())
    return width / height


def download_button(c, small=False, lang="en"):
    cls = "btn small" if small else "btn"
    if APP_STORE_URL and small:
        return f'<a class="{cls}" href="{e(APP_STORE_URL)}">{e(c["nav"]["download"])}</a>'
    if APP_STORE_URL:
        # Apple's own badge, unchanged, in the page's language (English where Apple has no Mac App Store badge).
        return (f'<a class="store-badge" href="{e(APP_STORE_URL)}"><img src="{{REL}}assets/badge/{lang}.svg?v={ASSET_VERSION}" '
                f'alt="{e(c["cta"]["download"])}" width="{round(badge_ratio(lang) * 56)}" height="56"></a>')
    label = c["nav"]["download"] if small else c["cta"]["coming_soon"]
    return f'<span class="{cls} soon">{e(label)}</span>'


def app_store_id():
    match = re.search(r"id(\d+)", APP_STORE_URL)
    return match.group(1) if match else ""


def store_link(path):
    """The App Store link for a button on the page at this path: guides count as their own campaign."""
    if not (APP_STORE_URL and CAMPAIGN_PROVIDER):
        return APP_STORE_URL
    campaign = "site-guides" if path.startswith("guides/") else "site"
    return f"{APP_STORE_URL}?pt={CAMPAIGN_PROVIDER}&ct={campaign}&mt=8"


def page(lang, c, path, title, description, body, jsonld, languages, not_found=False):
    """path: site path without language prefix, like '' or 'guides/mute-zoom-with-airpods/'.

    not_found: the 404 page, which GitHub Pages serves at any depth, so its links are absolute."""
    name, og_locale, direction = LANGS[lang]
    full = prefix(lang) + path
    base = base_for(path)
    here = page_languages(path, languages)
    rel = f"{TARGETS[TARGET][0]}/" if not_found else "../" * full.count("/")
    url = f"{base}/{full}"
    alternates = "\n".join(
        f'<link rel="alternate" hreflang="{code}" href="{base}/{prefix(code)}{path}">' for code in here
    ) + f'\n<link rel="alternate" hreflang="x-default" href="{base}/{path}">'
    robots = "noindex" if not_found else "index, follow, max-image-preview:large, max-snippet:-1"
    head_links = "" if not_found else f'<link rel="canonical" href="{url}">\n{alternates}'
    og_alternates = "\n".join(
        f'<meta property="og:locale:alternate" content="{LANGS[code][1]}">' for code in here if code != lang
    )
    og_image = f"{base}/{image(lang, 'og', 'png')}"
    home = f"{rel}{prefix(lang)}"
    guides_links = "\n".join(
        f'<li><a href="{home}guides/{g["slug"]}/">{e(g["h1"])}</a></li>' for g in c["guides"][:5]
    )
    spendry = SPENDRY_LINKS.get(lang) or SPENDRY_LINKS["en"]
    spendry_links = "".join(f'<li><a href="{spendry[url]}">{e(spendry[text])}</a></li>'
                            for text, url in (("label", "home"), ("debt", "debt_url"), ("cc", "cc_url")))
    current = ' aria-current="page"'
    # A language that doesn't have this page gets a link to its home page instead.
    lang_links = "\n".join(
        f'<a href="{rel}{prefix(code)}{"" if not_found or code not in here else path}" hreflang="{code}" lang="{code}"{current if code == lang else ""}>{e(LANGS[code][0])}</a>'
        for code in languages
    )
    extra_links = "".join(f'<li><a href="{home}{extra}">{e(c[key]["nav"])}</a></li>'
                          for key, extra in EXTRA_PAGES if lang in PAGE_LANGS.get(extra, ()))
    ld = "\n".join(f'<script type="application/ld+json">{json.dumps(item, ensure_ascii=False)}</script>' for item in jsonld)
    store_banner = f'<meta name="apple-itunes-app" content="app-id={app_store_id()}">\n' if app_store_id() else ""
    bing_verify = (f'<meta name="msvalidate.01" content="{BING_SITE_VERIFICATION}">\n'
                   if BING_SITE_VERIFICATION and lang == "en" and path == "" and not not_found else "")
    analytics = (
        f"<script type=\"module\" src=\"https://static.cloudflareinsights.com/beacon.min.js\" data-cf-beacon='{{\"token\": \"{WEB_ANALYTICS_TOKEN}\"}}'></script>\n"
        if WEB_ANALYTICS_TOKEN else ""
    )
    # The English home page is also the door for everyone: it opens the visitor's language, or the one they last
    # picked in the footer. Search engines read it in English and find every language through hreflang.
    choose_language = ""
    if lang == "en" and path == "" and not not_found:
        codes = json.dumps([prefix(code).rstrip("/") for code in languages])
        choose_language = (
            "<script>(function(){var codes=" + codes + ",saved;try{saved=localStorage.getItem('muffle-lang')}catch(e){}"
            "function pick(tag){var t=String(tag||'').toLowerCase();if(!t)return null;"
            "if(t.indexOf('zh')===0)return /hant|tw|hk|mo/.test(t)?'zh-hant':'zh-hans';"
            "if(t.indexOf('pt')===0)return t.indexOf('pt-pt')===0?'pt-pt':'pt-br';"
            "var base=t.split('-')[0];base={'no':'nb','nn':'nb','iw':'he','in':'id'}[base]||base;"
            "return codes.indexOf(t)>=0?t:(codes.indexOf(base)>=0?base:null)}"
            "var wanted=saved?[saved]:(navigator.languages||[navigator.language]);"
            "for(var i=0;i<wanted.length;i++){var code=pick(wanted[i]);"
            "if(code){if(code!=='en')location.replace(code+'/'+location.search+location.hash);return}}})()</script>\n"
        )
    html = f"""<!doctype html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{choose_language}<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta name="robots" content="{robots}">
{head_links}
<meta property="og:type" content="website">
<meta property="og:site_name" content="Muffle">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{og_image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{e(c['meta']['og_title'])}">
<meta property="og:locale" content="{og_locale}">
{og_alternates}
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(description)}">
<meta name="twitter:image" content="{og_image}">
<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
<meta name="format-detection" content="telephone=no">
{bing_verify}{store_banner}<link rel="icon" type="image/png" sizes="192x192" href="{rel}assets/icon-192.png?v={ASSET_VERSION}">
<link rel="icon" type="image/png" sizes="64x64" href="{rel}assets/icon-64.png?v={ASSET_VERSION}">
<link rel="apple-touch-icon" href="{rel}assets/icon-180.png?v={ASSET_VERSION}">
<link rel="stylesheet" href="{rel}assets/site.css?v={ASSET_VERSION}">
<script>document.documentElement.classList.add("js");if(!matchMedia("(prefers-reduced-motion: reduce)").matches)document.documentElement.classList.add("motion")</script>
<script src="{rel}assets/site.js?v={ASSET_VERSION}" defer></script>
{analytics}{ld}
</head>
<body>
<header class="nav"><div class="wrap">
<a class="brand" href="{home}"><img src="{rel}assets/icon-64.png?v={ASSET_VERSION}" alt="" width="26" height="26">Muffle</a>
<nav aria-label="{e(c['nav']['menu'])}"><a href="{home}#features">{e(c['nav']['features'])}</a><a href="{home}guides/">{e(c['nav']['guides'])}</a><a href="{home}support/">{e(c['nav']['support'])}</a></nav>
{download_button(c, small=True)}
</div></header>
{body.replace("{REL}", rel).replace("{HOME}", home)}
<footer><div class="wrap">
<div class="cols">
<div><h4>{e(c['footer']['product'])}</h4><ul><li><a href="{home}">{e(c['nav']['home'])}</a></li><li><a href="{home}guides/">{e(c['footer']['guides'])}</a></li>{extra_links}<li><a href="{home}support/">{e(c['footer']['support'])}</a></li><li><a href="{home}privacy/">{e(c['footer']['privacy'])}</a></li><li><a href="mailto:{SUPPORT_EMAIL}">{e(c['footer']['contact'])}</a></li></ul></div>
<div><h4>{e(c['footer']['guides'])}</h4><ul>{guides_links}</ul></div>
<div><h4>Spendry</h4><ul>{spendry_links}</ul></div>
<div class="wide"><h4>{e(c['footer']['language'])}</h4><div class="langs">{lang_links}</div></div>
</div>
<p class="copy">{e(c['footer']['copyright'])}</p>
</div></footer>
</body>
</html>
"""
    # Buttons only: the plain link stays in the structured data and in llms.txt.
    return html.replace(f'href="{e(APP_STORE_URL)}"', f'href="{e(store_link(path))}"')


# The same three things are named on every page, so search engines and AI assistants read them as one.
APP_ID, ORG_ID, SITE_ID = NEW_BASE + "/#app", NEW_BASE + "/#organization", NEW_BASE + "/#website"
# Update these two when a new version is on the App Store (and the version rows in content/en.json, under "about").
VERSION = "1.1"
RELEASED = "2026-12-15"


def organization_ld():
    return {"@type": "Organization", "@id": ORG_ID, "name": "Muffle", "url": NEW_BASE + "/",
            "logo": {"@type": "ImageObject", "url": f"{NEW_BASE}/assets/icon-180.png"}, "email": SUPPORT_EMAIL,
            "sameAs": [APP_STORE_URL]}


def app_ld(lang, c, url):
    shots = [f"{NEW_BASE}/{image(lang, name)}" for name in ("ui-panel-live-light", "ui-panel-muted-light", "card-reminder-light",
                                                            "card-pills-light", "card-calls-light", "card-suggestion-light",
                                                            "card-keyboard-light", "ui-settings-general-light")]
    data = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "@id": APP_ID,
        "name": "Muffle",
        "alternateName": "Muffle: Mic Mute Button",
        "operatingSystem": "macOS 14 or later",
        "applicationCategory": "UtilitiesApplication",
        "applicationSubCategory": "Productivity",
        "description": c["meta"]["home_description"],
        "url": url,
        "image": f"{NEW_BASE}/{image(lang, 'og', 'png')}",
        "screenshot": shots,
        "featureList": [f["title"] for f in c["features"]["items"]],
        "inLanguage": lang,
        "softwareRequirements": "macOS 14 Sonoma or later",
        "softwareVersion": VERSION,
        "datePublished": RELEASED,
        # Free to download and to try; one payment unlocks it. Both are true, so both are stated.
        "offers": [
            {"@type": "Offer", "name": "Free trial", "price": "0", "priceCurrency": "USD",
             "description": "Free to download. Every feature is free for 3 days.",
             "availability": "https://schema.org/InStock", "url": APP_STORE_URL},
            {"@type": "Offer", "name": "One-time purchase", "price": PRICE_US.replace("US$", ""), "priceCurrency": "USD",
             "description": "Unlocks Muffle for good after the trial. No subscription. United States price; "
                            "the App Store shows the price in other currencies.",
             "availability": "https://schema.org/InStock", "url": APP_STORE_URL},
        ],
        "isAccessibleForFree": False,
        "author": organization_ld(),
        "publisher": organization_ld(),
        "isPartOf": {"@id": SITE_ID},
    }
    if APP_STORE_URL:
        data["downloadUrl"] = data["installUrl"] = APP_STORE_URL
        data["sameAs"] = [APP_STORE_URL]
    return data


def website_ld(lang, c):
    # Google takes the site name from this, on the home page at the root. Every language points at the same site.
    return {"@context": "https://schema.org", "@type": "WebSite", "@id": SITE_ID, "name": "Muffle",
            "alternateName": ["Muffle for Mac", "Muffle Mic Mute"], "url": f"{NEW_BASE}/", "inLanguage": lang,
            "description": c["meta"]["home_description"], "publisher": organization_ld(), "about": {"@id": APP_ID}}


FILM_DATE = "2026-10-01T12:00:00+03:00"


def film_file(lang, ext):
    """The film in the page's language, or the English one when that language has none."""
    localized = os.path.join(ROOT, "assets", "video", f"{lang}.{ext}")
    return f"assets/video/{lang if os.path.exists(localized) else 'en'}.{ext}"


def film_html(lang, c):
    """The App Store preview film: muted while it plays in view (site.js), sound on request, the poster until then."""
    f = c["film"]
    speaker = ('<svg class="off" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9h4l5-4v14l-5-4H4z" fill="currentColor"/>'
               '<path d="M16.5 9.5l5 5m0-5l-5 5" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/></svg>'
               '<svg class="on" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9h4l5-4v14l-5-4H4z" fill="currentColor"/>'
               '<path d="M16 8.5a5 5 0 0 1 0 7M18.6 6a8.5 8.5 0 0 1 0 12" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/></svg>')
    play = ('<svg class="play" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z" fill="currentColor"/></svg>'
            '<svg class="pause" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" fill="currentColor"/></svg>')
    return f"""<section class="film" aria-labelledby="film-title">
<div class="wrap">
<h2 class="headline reveal" id="film-title">{e(f['title'])}</h2>
<div class="film-frame reveal">
<video class="film-video" muted playsinline loop preload="none" width="1920" height="1080" poster="{{REL}}{film_file(lang, 'webp')}" data-src="{{REL}}{film_file(lang, 'mp4')}" aria-label="{e(f['alt'])}"></video>
<button class="film-btn film-play" type="button" aria-label="{e(f['play'])}" data-play="{e(f['play'])}" data-pause="{e(f['pause'])}">{play}</button>
<button class="film-btn film-sound" type="button" aria-pressed="false" aria-label="{e(f['sound_on'])}" data-on="{e(f['sound_on'])}" data-off="{e(f['sound_off'])}">{speaker}</button>
</div>
</div>
</section>"""


def film_ld(lang, c):
    f = c["film"]
    return {"@context": "https://schema.org", "@type": "VideoObject", "name": f["name"], "description": f["alt"],
            "thumbnailUrl": f"{NEW_BASE}/{film_file(lang, 'webp')}", "contentUrl": f"{NEW_BASE}/{film_file(lang, 'mp4')}",
            "uploadDate": FILM_DATE, "duration": "PT28S", "width": 1920, "height": 1080, "inLanguage": lang}


def faq_ld(items):
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": item["q"], "acceptedAnswer": {"@type": "Answer", "text": item["a"]}} for item in items
        ],
    }


def faq_html(items):
    return "\n".join(
        f'<details class="reveal"><summary>{e(i["q"])}</summary><div class="answer"><p>{e(i["a"])}</p></div></details>'
        for i in items
    )


# Feature cards for the sideways strip: which JSON item, which picture the app rendered for it (card-<name>),
# and the key of its description. Settings close-ups get a little more room than the small parts.
RAIL = [
    (0, "airpods", "image_airpods_alt"), (2, "reminder", "image_reminder_alt"), (1, "shortcut", "image_shortcut_alt"),
    (5, "level", "image_level_alt"), (4, "pills", "image_pills_alt"), (8, "keyboard", "image_keyboard_alt"),
    (9, "remute", "image_remute_alt"), (10, "suggestion", "image_suggestion_alt"), (3, "calls", "image_automation_alt"),
    (6, "disconnect", "image_disconnect_alt"), (7, "automation", "image_shortcuts_alt"), (11, "status", "image_status_alt"),
]
SETTINGS_CARDS = {"airpods", "keyboard", "calls", "automation", "status"}


def scene_html(lang, c):
    """The real panel, rendered by the app, as the sources of a canvas the script draws on: the whole panel live
    and muted at 2x, and sharper close-ups for the zoom (the mute part and the call row at 8x, microphones to
    footer at 4x). data-layout tells the script where everything sits."""
    layout = panel_layout(lang)
    sources = [("panel-live", "ui-panel-live"), ("panel-muted", "ui-panel-muted"), ("head-live", "ui-head-live"),
               ("head-muted", "ui-head-muted"), ("call-live", "ui-call-live"), ("call-muted", "ui-call-muted"),
               ("lower", "ui-lower")]
    pictures = "".join(
        f'<div data-layer="{name}">{theme_picture(lang, base, c["hero"]["image_alt"], lazy=False, priority=name == "panel-live")}</div>'
        for name, base in sources
    )
    return f"""<div class="scene" data-layout='{json.dumps(layout)}'>
<canvas role="img" aria-label="{e(c["hero"]["image_alt"])}"></canvas>
<div class="scene-src" hidden>{pictures}</div>
</div>"""


def tour_html(lang, c):
    """The Settings window, pane by pane as the page scrolls; each step can be picked."""
    tour = c["tour"]
    panes = ["general", "calls", "keyboard", "panel"]
    texts = "".join(
        f'<div class="ts" data-step="{i}" role="tab" tabindex="0" aria-controls="tour-{i}" aria-selected="{"true" if i == 0 else "false"}">'
        f'<h3>{e(step["title"])}</h3><p>{e(step["text"])}</p></div>'
        for i, step in enumerate(tour["steps"])
    )
    shots = "".join(
        f'<div class="tf" data-step="{i}" id="tour-{i}" role="tabpanel">{theme_picture(lang, f"ui-settings-{pane}", tour["steps"][i]["title"])}</div>'
        for i, pane in enumerate(panes)
    )
    dots = "".join(f'<button type="button" aria-label="{e(step["title"])}"></button>' for step in tour["steps"])
    return f"""<section class="tour" id="settings">
<div class="tour-pin">
<div class="wrap"><h2 class="headline">{e(tour["title"])}</h2></div>
<div class="wrap tour-grid"><div class="tour-text" role="tablist">{texts}</div><div class="tour-shots">{shots}<div class="tour-dots">{dots}</div></div></div>
</div>
</section>"""


def home_page(lang, c, languages):
    url = f"{base_for('')}/{prefix(lang)}"
    hero = c["hero"]
    cinema = c["cinema"]
    apps = "".join(f"<li>{e(a)}</li>" for a in c["works_with"]["apps"])
    items = c["features"]["items"]
    cards = []
    for index, visual, alt_key in RAIL:
        f = items[index]
        kind = "pane" if visual in SETTINGS_CARDS else "part"
        media = f'<div class="rc-media {kind}">{theme_picture(lang, f"card-{visual}", c["features"][alt_key])}</div>'
        cards.append(f'<article class="rc"><h3>{e(f["title"])}</h3><p>{e(f["text"])}</p>{media}</article>')
    captions = [
        (cinema["mute_title"], cinema["mute_text"]),
        (cinema["panel_title"], cinema["panel_text"]),
        (cinema["mics_title"], cinema["mics_text"]),
        (cinema["level_title"], cinema["level_text"]),
        (cinema["toggles_title"], cinema["toggles_text"]),
    ]
    caps = "\n".join(f'<div class="cap" data-cap="{i + 1}"><h2>{e(t)}</h2><p>{e(x)}</p></div>' for i, (t, x) in enumerate(captions))
    statement = cinema["statement"]
    if " " in statement.strip():
        words = "".join(f'<span class="w">{e(word)}</span> ' for word in statement.split())
    else:
        words = "".join(f'<span class="w">{e(ch)}</span>' for ch in statement)
    stats = "".join(
        f'<div class="stat reveal" style="--d:{i * 90}ms"><span class="num" data-count="{e(s["value"])}">{e(s["value"])}</span>'
        f'<span class="label">{e(s["label"])}</span></div>'
        for i, s in enumerate(c["stats"]["items"])
    )
    how = "".join(f'<li class="reveal" style="--d:{i * 90}ms"><span class="step-num">{i + 1}</span><p>{e(s)}</p></li>'
                  for i, s in enumerate(c["how"]["steps"]))
    guides = "\n".join(
        f'<li class="reveal"><a href="{{HOME}}guides/{g["slug"]}/"><strong>{e(g["h1"])}</strong><span>{e(g["description"])}</span>'
        f'{icon("arrow", "ico go")}</a></li>'
        for g in c["guides"][:6]
    )
    body = f"""<main>
<section class="cinema" id="top">
<div class="cinema-pin">
<div class="cinema-view">{scene_html(lang, c)}</div>
<div class="caps">
<div class="cap cap-hero" data-cap="0">
<p class="eyebrow">{e(hero['eyebrow'])}</p>
<h1 class="display">{e(hero['title'])}</h1>
<p class="lead">{e(hero['subtitle'])}</p>
<div class="cta-row">{download_button(c, lang=lang)}<a class="more-link" href="#statement">{e(hero['secondary_cta'])}{icon("arrow", "ico chevron")}</a></div>
<p class="fine">{e(c['cta']['trial'])} {e(c['cta']['requirements'])}</p>
</div>
{caps}
</div>
</div>
<div class="cinema-still">{theme_picture(lang, "ui-panel-live", hero['image_alt'])}</div>
</section>
<section class="statement" id="statement">
<div class="wrap narrow"><p class="words">{words}</p></div>
</section>
<section class="works" aria-label="{e(c['works_with']['title'])}">
<div class="marquee"><div class="tracks"><ul>{apps}</ul><ul aria-hidden="true">{apps}</ul></div></div>
</section>
{film_html(lang, c)}
{tour_html(lang, c)}
<section class="rail" id="features">
<div class="rail-pin">
<div class="wrap"><h2 class="headline">{e(c['features']['title'])}</h2></div>
<div class="rail-view"><div class="rail-track">{"".join(cards)}</div></div>
</div>
</section>
<section class="stats">
<div class="wrap">
<h2 class="headline reveal">{e(c['stats']['title'])}</h2>
<div class="stat-grid">{stats}</div>
</div>
</section>
<section class="privacy-block">
<div class="wrap narrow center">
<div class="privacy-icon reveal">{icon("lock", "ico")}</div>
<h2 class="headline reveal">{e(c['privacy']['title'])}</h2>
<p class="lead reveal">{e(c['privacy']['text'])}</p>
</div>
</section>
<section class="how">
<div class="wrap">
<h2 class="headline reveal">{e(c['how']['title'])}</h2>
<ol class="how-steps">{how}</ol>
</div>
</section>
<section class="faq">
<div class="wrap narrow">
<h2 class="headline reveal">{e(c['faq']['title'])}</h2>
{faq_html(c['faq']['items'])}
</div>
</section>
<section class="more">
<div class="wrap">
<h2 class="headline reveal">{e(c['guides_index']['h1'])}</h2>
<ul class="guide-list">{guides}</ul>
<p class="center"><a class="more-link" href="{{HOME}}guides/">{e(c['guides_index']['intro'])}{icon("arrow", "ico chevron")}</a></p>
</div>
</section>
<section class="final">
<div class="final-inner">
<div class="wrap center">
<img class="final-icon" src="{{REL}}assets/icon-180.png?v={ASSET_VERSION}" alt="Muffle" width="148" height="148" loading="lazy">
<h2 class="display">{e(c['final_cta']['title'])}</h2>
<p class="lead">{e(c['final_cta']['text'])}</p>
<div class="final-cta">{download_button(c, lang=lang)}</div>
</div>
</div>
</section>
</main>"""
    ld = [app_ld(lang, c, url), website_ld(lang, c), faq_ld(c["faq"]["items"]), film_ld(lang, c)]
    return page(lang, c, "", c["meta"]["home_title"], c["meta"]["home_description"], body, ld, languages)


def guide_cards(guides, c):
    return "\n".join(
        f'<li class="reveal"><a href="{{HOME}}guides/{g["slug"]}/"><strong>{e(g["h1"])}</strong><span>{e(g["description"])}</span>'
        f'{icon("arrow", "ico go")}</a></li>'
        for g in guides
    )


def guides_index(lang, c, languages):
    gi = c["guides_index"]
    body = f"""<main class="article">
<header class="article-head wrap">
<nav class="crumbs" aria-label="Breadcrumb"><a href="{{HOME}}">Muffle</a><span>›</span>{e(gi['h1'])}</nav>
<h1 class="display reveal">{e(gi['h1'])}</h1>
<p class="lead reveal">{e(gi['intro'])}</p>
</header>
<div class="wrap guides-body"><ul class="guide-list">{guide_cards(c["guides"], c)}</ul></div>
</main>"""
    ld = [{
        "@context": "https://schema.org", "@type": "CollectionPage", "name": gi["title"], "description": gi["description"],
        "url": f"{base_for('guides/')}/{prefix(lang)}guides/", "inLanguage": lang,
        "hasPart": [{"@type": "TechArticle", "headline": g["h1"], "url": f"{base_for('guides/')}/{prefix(lang)}guides/{g['slug']}/"}
                    for g in c["guides"]],
    }]
    return page(lang, c, "guides/", gi["title"], gi["description"], body, ld, languages)


GUIDE_IMAGE = {
    "mute-microphone-on-mac": "ui-panel-muted",
    "mute-google-meet-with-airpods": "card-airpods",
    "mute-zoom-with-airpods": "ui-panel-muted",
    "mute-microsoft-teams-with-airpods": "card-calls",
    "mute-browser-calls": "ui-panel-live",
    "mute-discord-on-mac": "card-shortcut",
    "mute-slack-huddles": "card-pills",
    "mute-webex-on-mac": "card-pills",
    "stop-apps-changing-mic-volume": "card-level",
    "youre-muted-reminder": "card-reminder",
    "push-to-talk-on-mac": "card-keyboard",
    "mute-microphone-keyboard-shortcut-mac": "card-shortcut",
    "airpods-mute-not-working-on-mac": "card-airpods",
    "airpods-sound-quality-mac-calls": "card-suggestion",
    "mute-shortcuts-mac": "card-keyboard",
    "voice-isolation-mac": "ui-panel-live",
}


def guide_table(g):
    """An optional comparison table in a guide (the app shortcuts cheat sheet): a heading, the table and a note."""
    t = g.get("table")
    if not t:
        return ""
    head = "".join(f'<th scope="col">{e(cell)}</th>' for cell in t["head"])

    def key(cell):
        # A shortcut such as "⌘ ⇧ A" stays on one line; plain words ("A key you choose") may wrap on a phone.
        return e(cell.replace(" ", "\u00a0") if any(ch in cell for ch in "⌘⇧⌥⌃") else cell)

    rows = "".join(
        f'<tr><th scope="row">{e(row[0])}</th>' + "".join(f"<td>{key(cell)}</td>" for cell in row[1:]) + "</tr>" for row in t["rows"]
    )
    return (f'<h2 class="reveal">{e(t["title"])}</h2>\n'
            f'<div class="keys reveal" role="region" aria-label="{e(t["title"])}" tabindex="0"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{rows}</tbody></table></div>\n<p class="keys-note reveal">{e(t["note"])}</p>')


def guide_native(g):
    """What the call app or macOS can do by itself: a heading and a list (numbered when it is a recipe), with an
    optional script to copy under one of the items. A language shows it once it has its own translation."""
    n = g.get("native")
    if not n:
        return ""

    def code(i):
        if n.get("code") and n.get("code_after") == i + 1:
            return f'<pre class="code" dir="ltr"><code>{e(n["code"])}</code></pre>'
        return ""

    if n.get("ordered"):
        rows = "".join(f'<li class="reveal"><span class="step-num">{i + 1}</span><div><p>{e(t)}</p>{code(i)}</div></li>'
                       for i, t in enumerate(n["items"]))
        body = f'<ol class="how-steps compact">{rows}</ol>'
    else:
        rows = "".join(f'<li class="reveal">{e(t)}{code(i)}</li>' for i, t in enumerate(n["items"]))
        body = f'<ul class="tips">{rows}</ul>'
    return f'<h2 class="reveal">{e(n["title"])}</h2>\n{body}'


# The guides to offer under each guide, closest topic first. A guide without an entry gets the next ones in the list.
RELATED = {
    "mute-with-airpods-on-mac": ["airpods-mute-not-working-on-mac", "mute-facetime-on-mac", "mute-google-meet-with-airpods", "airpods-discord-mac"],
    "mute-google-meet-with-airpods": ["mute-browser-calls", "airpods-mute-not-working-on-mac", "mute-shortcuts-mac", "airpods-sound-quality-mac-calls"],
    "mute-zoom-with-airpods": ["mute-shortcuts-mac", "push-to-talk-on-mac", "airpods-mute-not-working-on-mac", "stop-apps-changing-mic-volume"],
    "mute-microsoft-teams-with-airpods": ["teams-airpods-microphone-mac", "mute-with-airpods-on-mac", "mute-shortcuts-mac", "push-to-talk-on-mac"],
    "mute-slack-huddles": ["mute-shortcuts-mac", "mute-discord-on-mac", "youre-muted-reminder", "mute-microphone-keyboard-shortcut-mac"],
    "mute-discord-on-mac": ["airpods-discord-mac", "push-to-talk-on-mac", "mute-shortcuts-mac", "stop-apps-changing-mic-volume"],
    "mute-webex-on-mac": ["mute-zoom-with-airpods", "mute-microsoft-teams-with-airpods", "mute-microphone-keyboard-shortcut-mac", "youre-muted-reminder"],
    "mute-browser-calls": ["mute-google-meet-with-airpods", "airpods-mute-not-working-on-mac", "mute-microphone-on-mac", "voice-isolation-mac"],
    "airpods-mute-not-working-on-mac": ["mute-with-airpods-on-mac", "mute-google-meet-with-airpods", "airpods-sound-quality-mac-calls", "teams-airpods-microphone-mac"],
    "mute-microphone-keyboard-shortcut-mac": ["mute-shortcuts-mac", "push-to-talk-on-mac", "mute-microphone-on-mac", "mute-discord-on-mac"],
    "mute-shortcuts-mac": ["mute-microphone-keyboard-shortcut-mac", "push-to-talk-on-mac", "mute-zoom-with-airpods", "mute-microsoft-teams-with-airpods"],
    "push-to-talk-on-mac": ["mute-discord-on-mac", "mute-microphone-keyboard-shortcut-mac", "mute-shortcuts-mac", "mute-zoom-with-airpods"],
    "stop-apps-changing-mic-volume": ["airpods-sound-quality-mac-calls", "voice-isolation-mac", "mute-microphone-on-mac", "turn-off-built-in-microphone-mac"],
    "mute-microphone-on-mac": ["turn-off-built-in-microphone-mac", "which-app-is-using-microphone-mac", "mute-with-airpods-on-mac", "mute-microphone-keyboard-shortcut-mac"],
    "youre-muted-reminder": ["which-app-is-using-microphone-mac", "mute-microphone-on-mac", "mute-facetime-on-mac", "voice-isolation-mac"],
    "airpods-sound-quality-mac-calls": ["mute-with-airpods-on-mac", "airpods-discord-mac", "teams-airpods-microphone-mac", "voice-isolation-mac"],
    "voice-isolation-mac": ["airpods-sound-quality-mac-calls", "stop-apps-changing-mic-volume", "youre-muted-reminder", "mute-microphone-on-mac"],
    "which-app-is-using-microphone-mac": ["mute-microphone-on-mac", "turn-off-built-in-microphone-mac", "youre-muted-reminder", "mute-browser-calls"],
    "turn-off-built-in-microphone-mac": ["mute-microphone-on-mac", "which-app-is-using-microphone-mac", "mute-microphone-keyboard-shortcut-mac", "airpods-sound-quality-mac-calls"],
    "mute-facetime-on-mac": ["mute-with-airpods-on-mac", "mute-zoom-with-airpods", "youre-muted-reminder", "voice-isolation-mac"],
    "airpods-discord-mac": ["mute-discord-on-mac", "airpods-sound-quality-mac-calls", "mute-with-airpods-on-mac", "push-to-talk-on-mac"],
    "teams-airpods-microphone-mac": ["mute-microsoft-teams-with-airpods", "airpods-sound-quality-mac-calls", "mute-with-airpods-on-mac", "airpods-mute-not-working-on-mac"],
}


def related_guides(c, g):
    """Four more guides: the ones picked for this guide, then the next ones in the list."""
    by_slug = {o["slug"]: o for o in c["guides"]}
    picked = [by_slug[slug] for slug in RELATED.get(g["slug"], []) if slug in by_slug and slug != g["slug"]]
    others = [o for o in c["guides"] if o["slug"] != g["slug"] and o not in picked]
    start = c["guides"].index(g) % len(others)
    return (picked + others[start:] + others[:start])[:4]


def guide_page(lang, c, g, languages):
    labels = c["guide_labels"]
    gbase = base_for(f"guides/{g['slug']}/")
    url = f"{gbase}/{prefix(lang)}guides/{g['slug']}/"
    intro = "\n".join(f'<p class="reveal">{e(p)}</p>' for p in g["intro"])
    steps = "".join(f'<li class="reveal"><span class="step-num">{i + 1}</span><p>{e(s)}</p></li>' for i, s in enumerate(g["steps"]))
    tips = "".join(f'<li class="reveal">{e(t)}</li>' for t in g["tips"])
    related = related_guides(c, g)
    visual = GUIDE_IMAGE.get(g["slug"], "ui-panel-live")
    body = f"""<main class="article">
<header class="article-head wrap narrow">
<nav class="crumbs" aria-label="Breadcrumb"><a href="{{HOME}}">Muffle</a><span>›</span><a href="{{HOME}}guides/">{e(c['guides_index']['h1'])}</a></nav>
<h1 class="headline reveal">{e(g['h1'])}</h1>
</header>
<div class="wrap narrow prose">
{intro}
{guide_table(g)}
{guide_native(g)}
<aside class="cta-box reveal"><img src="{{REL}}assets/icon-64.png?v={ASSET_VERSION}" alt="" width="44" height="44"><strong>{e(labels['try'])}</strong>{download_button(c, lang=lang)}</aside>
<h2 class="reveal">{e(g['steps_title'])}</h2>
<ol class="how-steps compact">{steps}</ol>
<figure class="guide-shot reveal{" card" if visual.startswith("card-") else ""}">{theme_picture(lang, visual, g["h1"])}</figure>
<ul class="tips">{tips}</ul>
<h2 class="reveal">{e(labels['faq'])}</h2>
{faq_html(g['faq'])}
</div>
<section class="more related-section">
<div class="wrap">
<h2 class="headline small reveal">{e(labels['related'])}</h2>
<ul class="guide-list">{guide_cards(related, c)}</ul>
</div>
</section>
</main>"""
    image_url = f"{gbase}/{image(lang, visual)}"
    ld = [
        {
            "@context": "https://schema.org", "@type": "TechArticle", "headline": g["h1"], "description": g["description"],
            "inLanguage": lang, "url": url, "mainEntityOfPage": url, "image": image_url,
            "dateModified": BUILD_DATE, "author": organization_ld(), "publisher": organization_ld(),
            "about": {"@type": "SoftwareApplication", "@id": APP_ID, "name": "Muffle", "operatingSystem": "macOS"},
            "isPartOf": {"@id": SITE_ID},
        },
        {
            "@context": "https://schema.org", "@type": "HowTo", "name": g["h1"], "description": g["description"],
            "inLanguage": lang, "url": url, "image": image_url,
            "step": [{"@type": "HowToStep", "position": i + 1, "text": s} for i, s in enumerate(g["steps"])],
        },
        faq_ld(g["faq"]),
        {
            "@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Muffle", "item": f"{base_for('')}/{prefix(lang)}"},
                {"@type": "ListItem", "position": 2, "name": c["guides_index"]["h1"], "item": f"{base_for('guides/')}/{prefix(lang)}guides/"},
                {"@type": "ListItem", "position": 3, "name": g["h1"], "item": url},
            ],
        },
    ]
    return page(lang, c, f"guides/{g['slug']}/", g["title"], g["description"], body, ld, languages)


def support_page(lang, c, languages):
    s = c["support"]
    sections = "\n".join(
        f'<h2 class="reveal">{e(sec["h"])}</h2><ul class="tips">{"".join(f"<li>{e(i)}</li>" for i in sec["items"])}</ul>'
        for sec in s["sections"]
    )
    body = f"""<main class="article">
<header class="article-head wrap narrow"><h1 class="headline reveal">{e(s['h1'])}</h1></header>
<div class="wrap narrow prose">
{sections}
<aside class="cta-box reveal"><strong>{e(s['contact_title'])}</strong><p>{e(s['contact_text'])} <a href="mailto:{SUPPORT_EMAIL}">{SUPPORT_EMAIL}</a></p></aside>
</div>
</main>"""
    ld = [{"@context": "https://schema.org", "@type": "WebPage", "name": s["title"], "description": s["description"],
           "url": f"{base_for('support/')}/{prefix(lang)}support/", "inLanguage": lang, "publisher": organization_ld()}]
    return page(lang, c, "support/", s["title"], s["description"], body, ld, languages)


def privacy_page(lang, c, languages, path="privacy/"):
    p = c["privacy_page"]
    sections = "\n".join(f"<h2>{e(sec['h'])}</h2>" + "".join(f"<p>{e(x)}</p>" for x in sec["p"]) for sec in p["sections"])
    body = f"""<main class="article">
<header class="article-head wrap narrow"><h1 class="headline reveal">{e(p['h1'])}</h1><p class="muted">{e(p['updated'])}</p></header>
<div class="wrap narrow prose">
<p class="lead-p">{e(p['intro'])}</p>
{sections}
<p>{e(p['contact'])} <a href="mailto:{SUPPORT_EMAIL}">{SUPPORT_EMAIL}</a></p>
</div>
</main>"""
    return page(lang, c, path, p["title"], p["description"], body, [], languages)


def crumbs_ld(lang, name, url):
    return {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Muffle", "item": f"{base_for('')}/{prefix(lang)}"},
            {"@type": "ListItem", "position": 2, "name": name, "item": url},
        ],
    }


def compare_page(lang, c, languages):
    """Mic mute apps for Mac, side by side. Every fact comes from the apps' own Mac App Store pages (see the page's
    date); the text and the table live in the content file under "compare"."""
    p = c["compare"]
    path = "mac-mic-mute-apps/"
    url = f"{base_for(path)}/{prefix(lang)}{path}"
    t = p["table"]
    head = "".join(f'<th scope="col">{e(cell)}</th>' for cell in t["head"])
    rows = "".join(f'<tr><th scope="row">{e(row[0])}</th>' + "".join(f"<td>{e(cell)}</td>" for cell in row[1:]) + "</tr>"
                   for row in t["rows"])
    intro = "\n".join(f'<p class="reveal">{e(x)}</p>' for x in p["intro"])
    choose = "".join(f'<li class="reveal">{e(x)}</li>' for x in p["choose"])
    differ = "".join(f'<li class="reveal">{e(x)}</li>' for x in p["muffle"])

    def app(a):
        by = f' <span class="muted">{e(a["by"])}</span>' if a.get("by") else ""
        link = (f' <a href="{e(a["url"])}" rel="noopener">{e(p["store_link"])}</a>' if a.get("url")
                else f' <a href="{e(APP_STORE_URL)}">{e(p["store_link"])}</a>')
        return f'<h3 class="reveal">{e(a["name"])}{by}</h3>\n<p class="reveal">{e(a["text"])}{link}</p>'

    apps = "\n".join(app(a) for a in p["apps"])
    body = f"""<main class="article">
<header class="article-head wrap narrow">
<nav class="crumbs" aria-label="Breadcrumb"><a href="{{HOME}}">Muffle</a><span>›</span>{e(p['nav'])}</nav>
<h1 class="headline reveal">{e(p['h1'])}</h1>
<p class="muted reveal">{e(p['updated'])}</p>
</header>
<div class="wrap narrow prose flush">
{intro}
<h2 class="reveal">{e(t['title'])}</h2>
</div>
<div class="wrap">
<div class="keys wide reveal" role="region" aria-label="{e(t['title'])}" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>
<p class="keys-note reveal">{e(t['note'])}</p>
</div>
<div class="wrap narrow prose">
<h2 class="reveal">{e(p['choose_title'])}</h2>
<ul class="tips">{choose}</ul>
<h2 class="reveal">{e(p['muffle_title'])}</h2>
<ul class="tips">{differ}</ul>
<aside class="cta-box reveal"><img src="{{REL}}assets/icon-64.png?v={ASSET_VERSION}" alt="" width="44" height="44"><strong>{e(c['guide_labels']['try'])}</strong>{download_button(c, lang=lang)}</aside>
<h2 class="reveal">{e(p['apps_title'])}</h2>
{apps}
<h2 class="reveal">{e(c['guide_labels']['faq'])}</h2>
{faq_html(p['faq'])}
</div>
</main>"""
    listed = [
        {"@type": "ListItem", "position": i + 1,
         "item": {"@type": "SoftwareApplication", "name": a["name"], "operatingSystem": "macOS",
                  "applicationCategory": "UtilitiesApplication", "url": a["url"] or APP_STORE_URL}
                 | ({"@id": APP_ID} if not a["url"] else {})}
        for i, a in enumerate(p["apps"])
    ]
    ld = [
        {"@context": "https://schema.org", "@type": "Article", "headline": p["h1"], "description": p["description"],
         "inLanguage": lang, "url": url, "mainEntityOfPage": url, "image": f"{base_for(path)}/{image(lang, 'og', 'png')}",
         "dateModified": BUILD_DATE, "author": organization_ld(), "publisher": organization_ld(), "isPartOf": {"@id": SITE_ID}},
        {"@context": "https://schema.org", "@type": "ItemList", "name": p["h1"], "numberOfItems": len(listed),
         "itemListElement": listed},
        faq_ld(p["faq"]),
        crumbs_ld(lang, p["nav"], url),
    ]
    return page(lang, c, path, p["title"], p["description"], body, ld, languages)


def about_page(lang, c, languages):
    """The fact sheet: what Muffle is, the facts people and AI assistants ask for, and images for the press."""
    p = c["about"]
    path = "about/"
    url = f"{base_for(path)}/{prefix(lang)}{path}"
    facts = "".join(f'<tr><th scope="row">{e(k)}</th><td>{e(v)}</td></tr>' for k, v in p["facts"])
    facts += f'<tr><th scope="row">{e(p["store_label"])}</th><td><a href="{e(APP_STORE_URL)}">apps.apple.com</a></td></tr>'
    facts += f'<tr><th scope="row">{e(p["contact_label"])}</th><td><a href="mailto:{SUPPORT_EMAIL}">{SUPPORT_EMAIL}</a></td></tr>'

    def sections(items):
        return "\n".join(f'<h2 class="reveal">{e(sec["h"])}</h2>' + "".join(f'<p class="reveal">{e(x)}</p>' for x in sec["p"])
                         for sec in items)

    features = "".join(f'<li class="reveal"><strong>{e(f["title"])}.</strong> {e(f["text"])}</li>' for f in c["features"]["items"])
    files = ["assets/icon-180.png", image(lang, "og", "png"), image(lang, "ui-panel-live-light"),
             image(lang, "ui-panel-live-dark"), image(lang, "ui-settings-general-light")]
    press = "".join(f'<li><a href="{{REL}}{f}">{e(label)}</a></li>' for label, f in zip(p["press_files"], files))
    more = (f'<li><a href="{{HOME}}guides/">{e(p["more_guides"])}</a></li>'
            + (f'<li><a href="{{HOME}}mac-mic-mute-apps/">{e(p["more_compare"])}</a></li>'
               if lang in PAGE_LANGS.get("mac-mic-mute-apps/", ()) else ""))
    body = f"""<main class="article">
<header class="article-head wrap narrow">
<nav class="crumbs" aria-label="Breadcrumb"><a href="{{HOME}}">Muffle</a><span>›</span>{e(p['nav'])}</nav>
<h1 class="headline reveal">{e(p['h1'])}</h1>
<p class="lead reveal">{e(p['lead'])}</p>
</header>
<div class="wrap narrow prose">
<h2 class="reveal">{e(p['facts_title'])}</h2>
<div class="keys facts reveal" role="region" aria-label="{e(p['facts_title'])}" tabindex="0"><table><tbody>{facts}</tbody></table></div>
<aside class="cta-box reveal"><img src="{{REL}}assets/icon-64.png?v={ASSET_VERSION}" alt="" width="44" height="44"><strong>{e(c['guide_labels']['try'])}</strong>{download_button(c, lang=lang)}</aside>
{sections(p['sections'])}
<h2 class="reveal">{e(p['features_title'])}</h2>
<ul class="tips">{features}</ul>
{sections(p['after'])}
<h2 class="reveal">{e(p['press_title'])}</h2>
<p class="reveal">{e(p['press_text'])}</p>
<ul class="tips">{press}</ul>
<h2 class="reveal">{e(p['more_title'])}</h2>
<ul class="tips">{more}</ul>
</div>
</main>"""
    ld = [
        {"@context": "https://schema.org", "@type": "AboutPage", "name": p["title"], "description": p["description"],
         "url": url, "inLanguage": lang, "dateModified": BUILD_DATE, "isPartOf": {"@id": SITE_ID},
         "about": {"@id": APP_ID}, "mainEntity": {"@id": APP_ID}, "publisher": organization_ld()},
        app_ld(lang, c, f"{NEW_BASE}/{prefix(lang)}"),
        crumbs_ld(lang, p["nav"], url),
    ]
    return page(lang, c, path, p["title"], p["description"], body, ld, languages)


def llms_txt(c, languages):
    """A plain summary of the site for AI assistants and their crawlers (llmstxt.org): what Muffle is, the facts
    people ask about, and where each guide lives. English only; every page links to its other languages itself."""
    guides = "\n".join(f"- [{g['title']}]({base_for('guides/')}/guides/{g['slug']}/): {g['description']}" for g in c["guides"])
    features = "\n".join(f"- {f['title']}: {f['text']}" for f in c["features"]["items"])
    faq = "\n".join(f"- {item['q']} {item['a']}" for item in c["faq"]["items"])
    codes = ", ".join(prefix(code).rstrip("/") for code in languages if code != "en")
    facts = "\n".join(f"- {k}: {v}" for k, v in c["about"]["facts"])
    return f"""# Muffle

> Muffle is a menu bar app for Mac that mutes your microphone in every app with a press of your AirPods or one keyboard shortcut. It turns the microphone itself off, so Google Meet, Zoom, Microsoft Teams, Slack, Discord and calls in any browser tab all hear silence.

Muffle is made by an independent developer and sold on the Mac App Store. It needs macOS 14 Sonoma or later and comes in {len(languages)} languages. It is free to download: every feature is free for 3 days, then a one-time purchase of {PRICE_US} (United States price) unlocks it. There is no subscription and no account. Muffle has no analytics and no tracking, and it never records, stores or sends audio.

- Mac App Store: {APP_STORE_URL}
- Website: {NEW_BASE}/
- Support: {SUPPORT_EMAIL}

## Facts
{facts}

## What Muffle does
{features}

## Questions people ask
{faq}

## Guides
{guides}

## More
- [About Muffle]({NEW_BASE}/about/): {c['about']['description']}
- [Mic mute apps for Mac, compared]({NEW_BASE}/mac-mic-mute-apps/): {c['compare']['description']}
- [Support]({base_for('support/')}/support/): {c['support']['description']}
- [Privacy]({base_for('privacy/')}/privacy/): {c['privacy_page']['description']}
- [Everything on this site as one text file]({NEW_BASE}/llms-full.txt)

## Languages
English is at {NEW_BASE}/. Every page also exists in these languages, at {NEW_BASE}/<code>/: {codes}.
"""


def llms_full_txt(c):
    """Everything the English site says, as one Markdown file for AI assistants: the facts, every guide in full,
    the comparison of mic mute apps, support and privacy."""
    a, cmp = c["about"], c["compare"]

    def table(head, rows):
        return "\n".join(["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)] + ["| " + " | ".join(r) + " |" for r in rows])

    out = [f"# Muffle\n\n> {a['lead']}\n",
           f"Source: {NEW_BASE}/ (the short version of this file is {NEW_BASE}/llms.txt). Last updated {BUILD_DATE}.\n",
           f"## {a['facts_title']}\n" + "\n".join(f"- {k}: {v}" for k, v in a["facts"])
           + f"\n- {a['store_label']}: {APP_STORE_URL}\n- {a['contact_label']}: {SUPPORT_EMAIL}\n"]
    for sec in a["sections"] + a["after"]:
        out.append(f"## {sec['h']}\n" + "\n\n".join(sec["p"]) + "\n")
    out.append(f"## {a['features_title']}\n" + "\n".join(f"- {f['title']}: {f['text']}" for f in c["features"]["items"]) + "\n")
    out.append(f"## {c['faq']['title']}\n" + "\n\n".join(f"### {i['q']}\n{i['a']}" for i in c["faq"]["items"]) + "\n")
    out.append(f"# {cmp['h1']}\n\nPage: {NEW_BASE}/mac-mic-mute-apps/\n\n{cmp['updated']}\n\n" + "\n\n".join(cmp["intro"]) + "\n\n"
               + table(cmp["table"]["head"], cmp["table"]["rows"]) + f"\n\n{cmp['table']['note']}\n\n"
               + f"## {cmp['choose_title']}\n" + "\n".join(f"- {x}" for x in cmp["choose"]) + "\n\n"
               + f"## {cmp['muffle_title']}\n" + "\n".join(f"- {x}" for x in cmp["muffle"]) + "\n\n"
               + f"## {cmp['apps_title']}\n" + "\n".join(f"- {x['name']}{' (' + x['by'] + ')' if x['by'] else ''}: {x['text']}" for x in cmp["apps"]) + "\n\n"
               + "\n\n".join(f"### {i['q']}\n{i['a']}" for i in cmp["faq"]) + "\n")
    out.append("# Guides\n")
    for g in c["guides"]:
        part = [f"## {g['h1']}\n\nPage: {base_for('guides/')}/guides/{g['slug']}/\n\n" + "\n\n".join(g["intro"])]
        if g.get("table"):
            part.append(f"### {g['table']['title']}\n" + table(g["table"]["head"], g["table"]["rows"]) + f"\n\n{g['table']['note']}")
        if g.get("native"):
            n = g["native"]
            lines = []
            for i, item in enumerate(n["items"]):
                lines.append(f"- {item}")
                if n.get("code") and n.get("code_after") == i + 1:
                    lines.append("\n```\n" + n["code"] + "\n```\n")
            part.append(f"### {n['title']}\n" + "\n".join(lines))
        part.append(f"### {g['steps_title']}\n" + "\n".join(f"{i + 1}. {step}" for i, step in enumerate(g["steps"])))
        part.append("\n".join(f"- {tip}" for tip in g["tips"]))
        part.append("\n\n".join(f"**{i['q']}** {i['a']}" for i in g["faq"]))
        out.append("\n\n".join(part) + "\n")
    s = c["support"]
    out.append(f"# {s['h1']}\n\n" + "\n\n".join(f"## {sec['h']}\n" + "\n".join(f"- {i}" for i in sec["items"]) for sec in s["sections"])
               + f"\n\n{s['contact_text']} {SUPPORT_EMAIL}\n")
    pp = c["privacy_page"]
    out.append(f"# {pp['h1']}\n\n{pp['updated']}\n\n{pp['intro']}\n\n"
               + "\n\n".join(f"## {sec['h']}\n" + "\n\n".join(sec["p"]) for sec in pp["sections"]) + "\n")
    return "\n".join(out)


# AI assistants and their crawlers, named so that nobody has to guess whether they are welcome.
AI_CRAWLERS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot",
               "Perplexity-User", "Google-Extended", "Applebot-Extended", "Amazonbot", "CCBot", "meta-externalagent")


def write(path, text):
    full = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text)


README = """# Muffle website

The website of [Muffle](https://muffleapp.com/), the mic mute button for Mac: mute your microphone in every app
with a press of your AirPods or one keyboard shortcut.

- Website: https://muffleapp.com/
- Mac App Store: https://apps.apple.com/app/muffle-mic-mute-button/id6817455178
- Guides: https://muffle.spendryapp.com/guides/
- Support: hello@spendryapp.com

This repository holds the built pages only; they are generated, so please do not edit them here.
"""


def sync_static():
    """The new address is a second repository: give it the assets and the small files that sit at the site root."""
    if OUT == ROOT:
        return
    os.makedirs(OUT, exist_ok=True)
    shutil.rmtree(os.path.join(OUT, "assets"), ignore_errors=True)
    # cp -c clones the files on APFS, so the copy takes no extra disk space; -p keeps the dates, so git sees no change.
    subprocess.run(["cp", "-cpR", os.path.join(ROOT, "assets"), os.path.join(OUT, "assets")], check=True)
    for name in os.listdir(ROOT):
        if name in ("favicon.ico", ".nojekyll") or re.fullmatch(r"google[0-9a-f]+\.html|[0-9a-f]{32}\.txt", name):
            shutil.copy2(os.path.join(ROOT, name), os.path.join(OUT, name))
    with open(os.path.join(OUT, "README.md"), "w") as f:
        f.write(README)


def site_paths(content):
    """Every page of the site, as its path without the language prefix."""
    return (["", "guides/"] + [f"guides/{g['slug']}/" for g in content["en"]["guides"]] + ["support/", "privacy/"]
            + [path for _, path in EXTRA_PAGES])


def build(target, content, languages):
    """Writes one copy of the site: the same pages for both addresses, and the root files of this one."""
    global TARGET, OUT
    TARGET = target
    base, OUT = TARGETS[target]
    sync_static()
    # Clear earlier output (language folders, guides, support, privacy), keep sources and assets.
    for code in LANGS:
        if code != "en":
            shutil.rmtree(os.path.join(OUT, code.lower()), ignore_errors=True)
    for folder in ["guides", "support", "privacy"] + [path.strip("/") for _, path in EXTRA_PAGES]:
        shutil.rmtree(os.path.join(OUT, folder), ignore_errors=True)

    pages = 0
    for lang in languages:
        c = content[lang]
        at = prefix(lang)
        write(at + "index.html", home_page(lang, c, languages))
        write(at + "guides/index.html", guides_index(lang, c, languages))
        for g in c["guides"]:
            write(f"{at}guides/{g['slug']}/index.html", guide_page(lang, c, g, languages))
        write(at + "support/index.html", support_page(lang, c, languages))
        write(at + "privacy/index.html", privacy_page(lang, c, languages))
        pages += 4 + len(c["guides"])
        for (_, path), make in zip(EXTRA_PAGES, (compare_page, about_page)):
            if lang in PAGE_LANGS[path]:
                write(at + path + "index.html", make(lang, c, languages))
                pages += 1
    # Older links point to /privacy.html; send them to /privacy/.
    write("privacy.html", '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Muffle Privacy Policy</title>'
          f'<link rel="canonical" href="{base_for("privacy/")}/privacy/"><meta http-equiv="refresh" content="0; url=privacy/">'
          '</head><body><a href="privacy/">Muffle Privacy Policy</a></body></html>\n')

    # The sitemap of each address lists the pages that are canonical there, and only those.
    entries, urls = [], []
    for path in site_paths(content):
        if base_for(path) != base:
            continue
        here = page_languages(path, languages)
        for lang in here:
            alternates = "".join(
                f'<xhtml:link rel="alternate" hreflang="{code}" href="{base}/{prefix(code)}{path}"/>' for code in here
            )
            alternates += f'<xhtml:link rel="alternate" hreflang="x-default" href="{base}/{path}"/>'
            entries.append(f"<url><loc>{base}/{prefix(lang)}{path}</loc><lastmod>{BUILD_DATE}</lastmod>{alternates}</url>")
            urls.append(f"{base}/{prefix(lang)}{path}")
    write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
          + "\n".join(entries) + "\n</urlset>\n")
    write("CNAME", base.split("://", 1)[1] + "\n")  # GitHub Pages custom domain
    write("robots.txt", "# Search engines, AI assistants and their crawlers are all welcome.\n"
          f"# A plain summary of the site for them: {base}/llms.txt (everything in one file: {base}/llms-full.txt)\n"
          + "".join(f"User-agent: {name}\n" for name in AI_CRAWLERS) + "Allow: /\nDisallow: /site/\n\n"
          f"User-agent: *\nAllow: /\nDisallow: /site/\n\nSitemap: {base}/sitemap.xml\n")
    write("llms.txt", llms_txt(content["en"], languages))
    write("llms-full.txt", llms_full_txt(content["en"]))
    write("404.html", page("en", content["en"], "404.html", "Muffle", content["en"]["meta"]["home_description"],
                           '<main class="article"><header class="article-head wrap narrow center"><h1 class="display">404</h1>'
                           '<p><a class="more-link" href="{HOME}">Muffle</a></p></header></main>', [], languages,
                           not_found=True))
    print(f"{target} ({base}): {len(languages)} languages, {pages} pages written, {len(urls)} in its sitemap")


def main():
    """python3 site/build.py            both copies
    python3 site/build.py old|new    one of them"""
    global ASSET_VERSION
    make_webp()
    ASSET_VERSION = asset_version()
    content = load_content()
    languages = [code for code in LANGS if code in content]
    for target in (sys.argv[1:] or list(TARGETS)):
        build(target, content, languages)


if __name__ == "__main__":
    main()
