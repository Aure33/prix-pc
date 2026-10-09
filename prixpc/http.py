"""Session HTTP partagée : User-Agent navigateur, retry/backoff, pause par domaine."""
import time
from urllib.parse import urlparse

import requests

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/128.0 Safari/537.36")

_session = requests.Session()
_session.headers.update({
    "User-Agent": BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.5",
})

# pause minimale entre deux requêtes vers un même marchand
POLITE_DELAY_S = 2.5
_last_hit = {}


def _wait_turn(url):
    host = urlparse(url).netloc
    elapsed = time.monotonic() - _last_hit.get(host, 0)
    if elapsed < POLITE_DELAY_S:
        time.sleep(POLITE_DELAY_S - elapsed)
    _last_hit[host] = time.monotonic()


def get_text(url, retries=2, timeout=20):
    """Renvoie le HTML/XML de la page, ou lève requests.HTTPError avec le code."""
    delay = 3.0
    for attempt in range(retries):
        _wait_turn(url)
        try:
            r = _session.get(url, timeout=timeout)
        except requests.RequestException:
            if attempt == retries - 1:
                raise
        else:
            if r.status_code == 200:
                # certains marchands ne déclarent pas le charset : on force l'UTF-8 détecté
                if r.encoding is None or r.encoding.lower() == "iso-8859-1":
                    r.encoding = r.apparent_encoding
                return r.text
            if r.status_code not in (429, 500, 502, 503, 504) or attempt == retries - 1:
                raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
        time.sleep(delay)
        delay *= 2
    raise RuntimeError(f"échec GET {url}")


def post_json(url, payload, headers=None, timeout=60):
    r = _session.post(url, json=payload, headers=headers or {}, timeout=timeout)
    if r.status_code == 429:
        retry = r.json().get("retry_after", 2) if r.headers.get("content-type", "").startswith("application/json") else 2
        time.sleep(float(retry))
        r = _session.post(url, json=payload, headers=headers or {}, timeout=timeout)
    if not r.ok:
        raise requests.HTTPError(f"{r.status_code} {url}: {r.text[:500]}", response=r)
    return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else None
