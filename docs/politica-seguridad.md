# Política de seguridad de catnet-webkit

Regla principal: **la seguridad va antes que la memoria.** Un parche de memoria nunca puede
retrasar una actualización de seguridad ni abrir un agujero nuevo.

## 1. Qué parches se aceptan

Solo ajustes de **memoria** en zonas de bajo riesgo:

- Cuándo y cuánto limpia el recolector de basura de JavaScriptCore (umbrales, tiempos).
- Tamaños y tiempos de cachés (memoria de páginas, recursos, imágenes).
- Cuándo se devuelve memoria al sistema (bmalloc/libpas, avisos de presión de memoria).

**Nunca** se tocan:

- Los compiladores JIT (Baseline, DFG, FTL) ni el intérprete.
- El análisis de HTML, CSS, JavaScript, imágenes, fuentes o vídeo.
- La comunicación entre procesos (IPC) ni el aislamiento (sandbox bubblewrap).
- Red, TLS, certificados, cookies, permisos u orígenes (same-origin).

Además, cada parche:

- Es **pequeño** (idealmente < 100 líneas) y hace **una** cosa.
- Tiene un **interruptor** en tiempo de ejecución (variable de entorno o ajuste) para apagarlo sin
  recompilar.
- Tiene su ficha en `docs/parches.md`: qué cambia, por qué, archivos y líneas, cómo se midió
  (antes/después) y cómo se desactiva.
- Si es útil para todo el mundo, se intenta enviar al propio WebKit (así deja de ser nuestro).

## 2. Plazos al salir una versión nueva de WebKitGTK

| Situación | Plazo para tener la versión nueva compilada y en uso |
|---|---|
| Aviso de seguridad (WSA) con fallos que **se están explotando** | 24–48 h |
| Aviso de seguridad sin explotación conocida | 7 días |
| Versión sin aviso de seguridad | Cuando convenga |

Si un parche **no encaja** en la versión nueva y hay un aviso de seguridad: se compila y se publica
**sin ese parche**, y se arregla después. Nunca al revés.

## 3. Verificación de lo que se descarga

- El tarball se verifica con la **firma OpenPGP** de los responsables de WebKitGTK (claves en
  `keys/`, huellas fijadas en `scripts/build-webkit.sh` y `scripts/webkit_watch.py`):
  - Adrián Pérez de Castro — `5AA3 BC33 4FD7 E336 9E7C 77B2 91C5 59DB E4C9 123B`
  - Carlos García Campos — `013A 0127 AC9C 65B3 4FFA 6252 6C10 09B6 9397 5393`
- La suma SHA-256 del archivo `.sums` es un segundo control (está en el mismo servidor, así que por
  sí sola no protege de un servidor manipulado).
- Las claves caducan y sus dueños las renuevan. **Se renuevan desde keys.openpgp.org buscando por
  huella**, nunca aceptando una huella distinta sin comprobarla por otra vía (webkitgtk.org/verifying.html).
  Nota (dic. 2026): la copia de la clave de Adrián en webkitgtk.org estaba caducada (abril 2026);
  la de keys.openpgp.org llega hasta marzo de 2027.

## 4. Cómo se compila

- Mismas protecciones que los paquetes de Arch Linux: `_FORTIFY_SOURCE=3`, `-fstack-protector-strong`,
  `-fstack-clash-protection`, `-fcf-protection` (CET), `_GLIBCXX_ASSERTIONS`, RELRO completo
  (`-z relro -z now`), pila no ejecutable.
- `-march=x86-64` (no `native`): el resultado debe funcionar en cualquier procesador x86-64.
- Aislamiento bubblewrap **obligatorio** (`-DENABLE_BUBBLEWRAP_SANDBOX=ON`).
- Al terminar, `build-webkit.sh` comprueba con `readelf` que todo lo anterior está de verdad en las
  librerías; si algo falla, la compilación no se usa.

## 5. Pruebas antes de usar una versión

1. Los parches encajan (`patch --dry-run`).
2. Comprobaciones de seguridad de `build-webkit.sh`.
3. Pruebas de JavaScriptCore (un subconjunto) — pendiente de automatizar.
4. Prueba de rendimiento de CatNet (`scripts/perf.py` del repositorio de CatNet): la memoria baja y no
   hay regresiones de tiempo o CPU.
5. Prueba manual en webs reales: YouTube, GitHub, un inicio de sesión, un captcha.

## 6. Pendiente

- Símbolos de depuración aparte (para analizar cuelgues sin engordar el paquete).
- Compilación reproducible en un contenedor limpio.
- Versión de Windows: allí WebKit y **todas sus dependencias** (GStreamer, libsoup, glib, librerías de
  imágenes…) van dentro de CatNet, así que también hay que vigilar sus fallos de seguridad.
