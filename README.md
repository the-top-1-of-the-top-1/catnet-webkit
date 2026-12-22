# catnet-webkit

Herramientas y parches para compilar y mantener el **WebKitGTK** que usa el navegador CatNet.

*English summary: build scripts, release watcher and (memory-only) patches for the WebKitGTK engine
used by the CatNet browser. Patches are published here as required by the LGPL.*

## Qué hay aquí

| Carpeta | Contenido |
|---|---|
| `scripts/build-webkit.sh` | Descarga WebKitGTK, **verifica su firma OpenPGP**, aplica `patches/`, compila con protecciones de seguridad y comprueba el resultado |
| `scripts/webkit_watch.py` | Vigilante: avisa cuando sale una versión estable nueva o un aviso de seguridad (WSA) y deja un informe |
| `systemd/` | Temporizador de usuario para ejecutar el vigilante una vez al día |
| `patches/` | Parches activos (ahora mismo, ninguno) |
| `experiments/descartados/` | Parches probados y descartados, con el motivo |
| `keys/` | Claves públicas de los responsables de WebKitGTK |
| `docs/politica-seguridad.md` | Reglas: qué se puede parchear, plazos de seguridad, verificación y compilación |
| `docs/parches.md` | Ficha de cada parche |

## Objetivo

Solo **reducir el uso de memoria** con cambios pequeños, medidos y desactivables, **sin perder
seguridad**: ver [`docs/politica-seguridad.md`](docs/politica-seguridad.md). Lo que sea útil para
todos se intenta enviar al propio WebKit.

## Compilar

Dependencias (Arch Linux): `cmake ninja gperf ruby ruby-erb ruby-getoptlong ruby-rexml unifdef clang
mold ccache glib2-devel gnupg` más las dependencias de compilación de `webkit2gtk-4.1`.

```
scripts/build-webkit.sh            # versión fijada en el script
scripts/build-webkit.sh 2.54.6     # otra versión estable
```

Se instala en `~/.local/opt/webkitgtk-catnet/install` (variable `WEBKIT_PREFIX`). Tarda ~15 min con
12 núcleos y ocupa ~4 GB durante la compilación.

## Vigilante

```
python3 -I scripts/webkit_watch.py --dry-run     # prueba: muestra el informe sin guardar nada
cp systemd/catnet-webkit-watch.* ~/.config/systemd/user/
systemctl --user enable --now catnet-webkit-watch.timer
```

Informes en `~/.local/state/catnet-webkit/informes/`.

## Licencia

- Los **parches** de WebKit se publican con la misma licencia que los archivos que modifican
  (LGPL-2.1 o posterior en WebCore/WebKit — ver `COPYING.LGPL-2.1` —, BSD-2-Clause en
  JavaScriptCore y bmalloc).
- Los **scripts y documentación** de este repositorio: licencia MIT (`LICENSE`).
