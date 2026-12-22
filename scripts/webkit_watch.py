#!/usr/bin/env python3
"""Vigilante de WebKitGTK para CatNet.

Revisa si hay una versión estable nueva o avisos de seguridad (WSA) nuevos,
y avisa con una notificación de escritorio y un informe en Markdown.
Solo lee y avisa: no descarga tarballs ni compila.

Uso: python3 -I scripts/webkit_watch.py [--dry-run] [--notify-first]
Solo biblioteca estándar.
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://webkitgtk.org"
RELEASES_URL = BASE + "/releases/"
SECURITY_URL = BASE + "/security.html"
USER_AGENT = "catnet-webkit-watch/1"
TIMEOUT = 30
MAX_BYTES = 2 * 1024 * 1024
MAX_INDEX_BYTES = 4 * 1024 * 1024  # el índice de versiones pesa ~360 KB

# Huellas fijadas de las claves de firma (primarias).
PINNED_FINGERPRINTS = {
    "5AA3BC334FD7E3369E7C77B291C559DBE4C9123B": "Adrián Pérez de Castro",
    "013A0127AC9C65B34FFA62526C1009B693975393": "Carlos García Campos",
}
KEY_WARN_DAYS = 30

EXPLOIT_PATTERNS = [
    "may have been exploited",
    "actively exploited",
    "exploited in the wild",
    "is aware of a report",
]


class WatchError(Exception):
    """Fallo de red o de lectura que impide la comprobación."""


# ---------------------------------------------------------------- puras

def parse_latest_stable(html):
    """Versión estable actual a partir del índice de releases, o None."""
    m = re.search(r"LATEST-STABLE-(\d+\.\d+\.\d+)", html)
    return m.group(1) if m else None


def wsa_sort_key(wsa_id):
    """(año, número) de un ID WSA-AAAA-NNNN."""
    m = re.fullmatch(r"WSA-(\d{4})-(\d+)", wsa_id)
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2)))


def parse_wsa_ids(html):
    """IDs WSA únicos de security.html, ordenados de menor a mayor."""
    ids = set(re.findall(r'href="/security/(WSA-\d{4}-\d+)\.html"', html))
    return sorted(ids, key=wsa_sort_key)


def version_tuple(v):
    """'2.54.5' -> (2, 54, 5). Partes no numéricas cuentan como 0."""
    parts = []
    for p in v.strip().split("."):
        m = re.match(r"\d+", p)
        parts.append(int(m.group(0)) if m else 0)
    return tuple(parts)


class _TextExtractor(HTMLParser):
    BLOCK = {"p", "li", "ul", "ol", "br", "div", "h1", "h2", "h3", "h4", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def html_to_text(html):
    p = _TextExtractor()
    p.feed(html)
    p.close()
    text = "".join(p.out)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def parse_advisory(html):
    """Extrae fecha, versiones, CVE y explotación activa de un aviso WSA."""
    text = html_to_text(html)
    date = None
    m = re.search(r"Date Reported:\s*([A-Za-z]+ \d{1,2}, \d{4})", text)
    if m:
        date = m.group(1)
    cves = []
    for c in re.findall(r"CVE-\d{4}-\d{4,7}", text):
        if c not in cves:
            cves.append(c)
    affected = []
    for v in re.findall(r"before (\d+\.\d+\.\d+)", text):
        if v not in affected:
            affected.append(v)
    affected.sort(key=version_tuple)
    low = text.lower()
    exploited = any(p in low for p in EXPLOIT_PATTERNS)
    return {
        "date": date,
        "cves": cves,
        "affected_before": affected,
        "fixed_in": affected[-1] if affected else None,
        "exploited": exploited,
    }


def news_section(text, version):
    """Sección de NEWS de `version` (hasta el siguiente "What's new in")."""
    lines = text.splitlines()
    out = []
    inside = False
    for ln in lines:
        if ln.startswith("What's new in"):
            if inside:
                break
            if re.search(r"\b" + re.escape(version) + r"\b", ln):
                inside = True
        if inside:
            out.append(ln)
    return "\n".join(out).strip()


def patched_files(patch_texts):
    """Archivos tocados por los parches (líneas '+++ b/<ruta>'), sin repetir."""
    files = []
    for t in patch_texts:
        for ln in t.splitlines():
            if ln.startswith("+++ b/"):
                f = ln[6:].split("\t")[0].strip()
                if f and f not in files:
                    files.append(f)
    return files


def urgency(new_advisories, new_stable, key_warns=()):
    """'critical' | 'normal' | None según lo hallado."""
    if any(a.get("exploited") for a in new_advisories):
        return "critical"
    if new_advisories or new_stable or key_warns:
        return "normal"
    return None


def deadline_text(new_advisories):
    if any(a.get("exploited") for a in new_advisories):
        return "explotación activa: actualizar en 24-48 h"
    if new_advisories:
        return "aviso de seguridad: actualizar en 7 días"
    return "sin aviso de seguridad: actualizar cuando convenga"


def report_reason(new_stable, new_advisories):
    if new_advisories:
        return new_advisories[-1]["id"]
    if new_stable:
        return new_stable
    return "inicial"


def key_warnings(colons_output, now, fingerprints):
    """Avisos sobre caducidad/huellas a partir de `gpg --with-colons --list-keys`.

    `now` es un epoch (segundos); `fingerprints` es un dict o conjunto de huellas
    fijadas de las claves primarias.
    """
    warns = []
    pinned = {f.upper() for f in fingerprints}
    seen_primary = set()
    current = None  # (tipo, caducidad, caps, etiqueta)
    pending = None
    for ln in colons_output.splitlines():
        f = ln.split(":")
        kind = f[0]
        if kind in ("pub", "sub"):
            expiry = int(f[6]) if len(f) > 6 and f[6].isdigit() else None
            caps = f[11] if len(f) > 11 else ""
            validity = f[1] if len(f) > 1 else ""
            pending = (kind, expiry, caps, validity)
            current = None
        elif kind == "fpr" and pending is not None:
            fpr = f[9].upper() if len(f) > 9 else "?"
            kind0, expiry, caps, validity = pending
            pending = None
            primary = kind0 == "pub"
            if primary:
                seen_primary.add(fpr)
                if fpr not in pinned:
                    warns.append(
                        f"ATENCIÓN: la clave {fpr} del directorio keys/ NO coincide con "
                        "ninguna huella fijada (¿clave sustituida?)"
                    )
            elif "s" not in caps.lower():
                continue
            label = ("clave primaria " if primary else "subclave de firma ") + fpr
            if expiry is not None:
                days = (expiry - now) / 86400
                if validity == "e" or days < 0:
                    warns.append(
                        f"La {label} ya caducó: renovar desde keys.openpgp.org por huella"
                    )
                elif days < KEY_WARN_DAYS:
                    warns.append(
                        f"La {label} caduca en {int(days)} días: renovar desde "
                        "keys.openpgp.org por huella"
                    )
            elif validity == "e":
                warns.append(
                    f"La {label} ya caducó: renovar desde keys.openpgp.org por huella"
                )
    for fpr in pinned - seen_primary:
        warns.append(
            f"ATENCIÓN: falta en keys/ la clave con huella fijada {fpr}"
        )
    return warns


def render_report(date, old_stable, new_stable, news, advisories, files,
                  key_warns, deadline, first=False, has_patches=True):
    """Informe en Markdown."""
    L = [f"# Informe del vigilante de WebKitGTK ({date})", ""]
    if first:
        L += ["Primera ejecución: se registra el estado actual como referencia.", ""]
    L += ["## Versión estable", ""]
    if new_stable:
        if old_stable and old_stable != new_stable:
            L.append(f"Versión nueva: **{old_stable} → {new_stable}**")
        elif first or not old_stable:
            L.append(f"Versión estable actual: **{new_stable}**")
        else:
            L.append(f"Sin cambios: {new_stable}")
    else:
        L.append("No se pudo determinar la versión estable.")
    L.append("")
    if news:
        L += ["### Notas de la versión (NEWS)", "", "```", news, "```", ""]
    L += ["## Avisos de seguridad", ""]
    if not advisories:
        L += ["Ninguno nuevo.", ""]
    for a in advisories:
        L.append(f"### {a['id']}" + (f" ({a['date']})" if a.get("date") else ""))
        L.append("")
        L.append(f"- URL: {BASE}/security/{a['id']}.html")
        if a.get("affected_before"):
            L.append("- Afectadas: antes de " + ", ".join(a["affected_before"]))
        if a.get("fixed_in"):
            L.append(f"- Arreglado en: {a['fixed_in']} o posterior")
        cves = a.get("cves") or []
        L.append(f"- CVE ({len(cves)}): " + (", ".join(cves) if cves else "ninguno"))
        L.append(
            "- **Explotación activa mencionada: SÍ**"
            if a.get("exploited") else "- Explotación activa mencionada: no"
        )
        L.append("")
    if key_warns:
        L += ["## Claves de firma", ""] + [f"- {w}" for w in key_warns] + [""]
    L += ["## Archivos de nuestros parches", ""]
    if has_patches and files:
        L += [f"- `{f}`" for f in files]
        L += ["", "Revisar estos archivos en la versión nueva antes de rebasar los parches."]
    elif has_patches:
        L.append("Los parches no tocan ningún archivo reconocible.")
    else:
        L.append("No hay parches en `patches/`.")
    L += ["", "## Plazo recomendado", "", f"- {deadline}", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- E/S

def fetch(url, limit=MAX_BYTES):
    if not url.startswith("https://"):
        raise WatchError(f"URL no https rechazada: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(limit + 1)
    except Exception as e:  # urllib lanza varios tipos
        raise WatchError(f"error de red en {url}: {e}") from e
    if len(data) > limit:
        raise WatchError(f"respuesta demasiado grande en {url}")
    return data.decode("utf-8", errors="replace")


def state_dir_default():
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "catnet-webkit"


def load_state(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return None


def write_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def ensure_private_dir(p):
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass


def read_patches(repo):
    texts = []
    for p in sorted((repo / "patches").glob("*.patch")):
        try:
            texts.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError as e:
            print(f"no se pudo leer {p}: {e}", file=sys.stderr)
    return texts


def check_keys(repo, now):
    keys = sorted((repo / "keys").glob("*.asc"))
    if not keys:
        return ["No hay claves en keys/ (se esperaban las de firma de WebKitGTK)"]
    if shutil.which("gpg") is None:
        print("gpg no está instalado: no se comprueban las claves", file=sys.stderr)
        return []
    home = tempfile.mkdtemp(prefix="catnet-gpg-")
    try:
        os.chmod(home, 0o700)
        env = dict(os.environ, GNUPGHOME=home)
        for k in keys:
            r = subprocess.run(
                ["gpg", "--batch", "--quiet", "--import", str(k)],
                env=env, capture_output=True, text=True, timeout=60,
            )
            if r.returncode != 0:
                print(f"gpg no pudo importar {k.name}: {r.stderr.strip()}", file=sys.stderr)
        r = subprocess.run(
            ["gpg", "--batch", "--with-colons", "--list-keys"],
            env=env, capture_output=True, text=True, timeout=60,
        )
        if r.returncode != 0:
            print(f"gpg --list-keys falló: {r.stderr.strip()}", file=sys.stderr)
            return []
        return key_warnings(r.stdout, now, PINNED_FINGERPRINTS)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"error ejecutando gpg: {e}", file=sys.stderr)
        return []
    finally:
        shutil.rmtree(home, ignore_errors=True)


def notify(title, body, level):
    try:
        r = subprocess.run(
            ["notify-send", "--app-name=CatNet WebKit", f"--urgency={level}", title, body],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode != 0:
            print(f"notify-send falló: {r.stderr.strip()}", file=sys.stderr)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"no se pudo notificar: {e}", file=sys.stderr)


def run(args):
    repo = Path(args.repo).resolve()
    state_dir = Path(args.state_dir) if args.state_dir else state_dir_default()
    state_file = state_dir / "state.json"
    state = load_state(state_file)
    first = state is None
    now = datetime.datetime.now()

    # Red: si algo falla no se toca el estado.
    try:
        stable = parse_latest_stable(fetch(RELEASES_URL, MAX_INDEX_BYTES))
        if stable is None:
            raise WatchError("no se encontró LATEST-STABLE en el índice de versiones")
        wsa_ids = parse_wsa_ids(fetch(SECURITY_URL))
        if not wsa_ids:
            raise WatchError("no se encontraron avisos WSA en security.html")
        last_stable = None if first else state.get("last_stable")
        last_wsa = None if first else state.get("last_wsa")
        new_stable = None
        if first or (last_stable and version_tuple(stable) > version_tuple(last_stable)):
            new_stable = stable
        if first:
            new_ids = []
        elif last_wsa:
            new_ids = [w for w in wsa_ids if wsa_sort_key(w) > wsa_sort_key(last_wsa)]
        else:
            new_ids = []
        advisories = []
        for w in new_ids:
            info = parse_advisory(fetch(f"{BASE}/security/{w}.html"))
            info["id"] = w
            advisories.append(info)
        news = ""
        if new_stable:
            try:
                news = news_section(
                    fetch(f"{BASE}/releases/webkitgtk-{stable}.tar.xz.news"), stable)
            except WatchError as e:
                print(f"sin notas NEWS: {e}", file=sys.stderr)
    except WatchError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    key_warns = check_keys(repo, now.timestamp())
    patch_texts = read_patches(repo)
    files = patched_files(patch_texts)
    # Una versión estable "nueva" en la primera ejecución no es una novedad.
    real_new_stable = None if first else new_stable
    level = urgency(advisories, real_new_stable, key_warns)

    report = None
    reason = None
    if first or level:
        reason = report_reason(real_new_stable, advisories) if not first else "inicial"
        report = render_report(
            now.strftime("%Y-%m-%d"), None if first else last_stable, stable, news,
            advisories, files, key_warns, deadline_text(advisories),
            first=first, has_patches=bool(patch_texts),
        )

    if args.dry_run:
        print(f"[dry-run] primera ejecución: {first}; estable: {stable}; "
              f"último WSA: {wsa_ids[-1]}; avisos nuevos: {[a['id'] for a in advisories]}; "
              f"urgencia: {level}")
        if report:
            print(report)
        else:
            print("[dry-run] nada que informar")
        return 0

    report_path = None
    if report:
        ensure_private_dir(state_dir)
        rdir = state_dir / "informes"
        ensure_private_dir(rdir)
        report_path = rdir / f"{now.strftime('%Y-%m-%d')}-{reason}.md"
        write_atomic(report_path, report)
    ensure_private_dir(state_dir)
    write_atomic(state_file, json.dumps(
        {"last_stable": stable, "last_wsa": wsa_ids[-1]}, indent=2) + "\n")

    if level and (not first or args.notify_first):
        parts = []
        if any(a["exploited"] for a in advisories):
            parts.append("EXPLOTACIÓN ACTIVA mencionada")
        if advisories:
            parts.append("avisos: " + ", ".join(a["id"] for a in advisories))
        if real_new_stable:
            parts.append(f"WebKitGTK {last_stable} → {real_new_stable}")
        parts += key_warns
        body = "\n".join(parts) + f"\nInforme: {report_path}"
        title = ("CatNet: aviso URGENTE de WebKitGTK" if level == "critical"
                 else "CatNet: novedades de WebKitGTK")
        notify(title, body, level)
    elif first and args.notify_first:
        notify("CatNet: vigilante de WebKitGTK activo",
               f"Estable {stable}, último aviso {wsa_ids[-1]}\nInforme: {report_path}",
               "normal")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Vigilante de WebKitGTK para CatNet")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--state-dir")
    ap.add_argument("--dry-run", action="store_true",
                    help="no escribe estado ni notifica; imprime el informe")
    ap.add_argument("--notify-first", action="store_true",
                    help="notifica también en la primera ejecución")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
