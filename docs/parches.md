# Fichas de parches

Una ficha por parche de `patches/` (y, al descartarlo, se mueve a `experiments/descartados/`).

Plantilla:

```
## NNNN-nombre.patch
- Estado: en pruebas | activo | descartado | enviado a WebKit (enlace)
- Qué cambia y por qué:
- Archivos y líneas:
- Interruptor para apagarlo:
- Medición (antes → después, con scripts/perf.py del repositorio de CatNet):
- Versiones de WebKitGTK en las que se probó:
```

## 0001-memoria-procesos-ocultos-gtk.patch (en `experiments/pendientes/`)
- Estado: aparcado (pendiente de revisar)
- Qué cambia y por qué: cuando ninguna página de un proceso web se ve (pestaña de fondo) durante
  `CATNET_HIDDEN_CLEANUP_SECONDS` (por defecto 120 s), el proceso libera memoria: borra el código
  JIT/bytecode que no se está ejecutando, recolecta basura, vacía la caché de recursos (conserva la
  de páginas anteriores) y devuelve al sistema la memoria libre. Es la idea del *memory reducer* de
  V8 y reutiliza tal cual la limpieza que Apple ya usa en Mac (`nonVisibleProcessMemoryCleanupTimerFired`,
  activada solo con `NON_VISIBLE_WEBPROCESS_MEMORY_CLEANUP_TIMER` en Mac). En GTK/WPE esa limpieza no
  sirve aunque se active, porque depende de `IsInWindow`, que sigue a la ventana: una pestaña oculta
  en un `GtkStack` sigue "en la ventana". El parche usa la visibilidad real (`IsVisible`).
- Archivos y líneas (sobre 2.54.5):
  - `Source/WebKit/WebProcess/WebProcess.h`: declaración de `catnetUpdateHiddenCleanup()`,
    `catnetHiddenCleanupTimerFired()` y del temporizador `m_catnetHiddenCleanupTimer`.
  - `Source/WebKit/WebProcess/WebProcess.cpp`: inicialización del temporizador en el constructor;
    llamada a `catnetUpdateHiddenCleanup()` en `removeWebPage()` y en `pageActivityStateDidChange()`
    cuando cambia `IsVisible`; las dos funciones nuevas y `catnetHiddenCleanupDelay()`.
  - Todo dentro de `#if PLATFORM(GTK) || PLATFORM(WPE)`; no toca JIT, análisis, IPC ni sandbox.
- Interruptor: `CATNET_HIDDEN_CLEANUP_SECONDS=0` lo desactiva (valores válidos 0–86400).
- Medición (2.54.5, YouTube pausado y oculto, 1 ronda): con el parche a 30 s la pestaña bajó 106 MB al
  cumplirse el plazo y quedó en 724–745 MB; sin parche, la recolección normal la dejó en 717–748 MB.
  Ahorro estable ≈ 0; sin tirones al volver.
- Limitación conocida: una página creada ya oculta (abierta en segundo plano) no arranca el
  temporizador hasta que se ve y se vuelve a ocultar.
- Versiones probadas: 2.54.5.

## 0002-caducidad-cache-paginas-anteriores.patch (en `experiments/pendientes/`)
- Estado: aparcado (escrito y compilado; sin medir)
- Archivo: `Source/WebKit/UIProcess/WebBackForwardCacheEntry.cpp` (constante `expirationDelay`, 30 min,
  pasa a función; solo GTK/WPE). 1 archivo, ~25 líneas.
- Qué hace: cada página guardada en la caché de «Atrás» (back/forward cache) mantiene vivo un proceso
  web suspendido entero hasta que caduca. Con `CATNET_BFCACHE_EXPIRATION_SECONDS=N` (1–1800) caduca a
  los N segundos; sin la variable o con un valor no válido, 30 min (comportamiento original).
- Interruptor: la propia variable de entorno.
- Medición previa (WebKit del sistema, una pestaña, 4 sitios + Atrás): con la caché quedaron 2 procesos
  suspendidos (526 y 175 MB), ~750 MB más que sin ella.
- Riesgo: nulo en seguridad (solo cambia un temporizador; no toca JIT, análisis, IPC ni sandbox).
- Versiones probadas: compila en 2.54.5 (sin `-Wunsafe-buffer-usage`: usa `parseInteger` de WTF).
