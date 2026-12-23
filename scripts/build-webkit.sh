#!/usr/bin/env bash
# Compila WebKitGTK (API 4.1, GTK 3) con los parches de patches/ en una carpeta aparte.
# No toca el WebKit del sistema. Para usarlo con CatNet:
#   LD_LIBRARY_PATH=$PREFIX/install/lib navegador
#
# Uso: scripts/build-webkit.sh [--clean] [VERSIÓN]
#   VERSIÓN  versión estable de WebKitGTK (por defecto, la fijada abajo)
#   --clean  borra la carpeta de compilación (no el código ni la caché de ccache)
#
# Variables: WEBKIT_PREFIX (por defecto ~/.local/opt/webkitgtk-catnet), JOBS (núcleos).
#
# Seguridad (ver docs/politica-seguridad.md):
#   - El tarball se verifica con la firma OpenPGP de los responsables de WebKitGTK; solo se aceptan
#     las huellas fijadas en PINNED_FPRS (claves en keys/). La suma SHA-256 del .sums es un segundo
#     control, no el principal (vive en el mismo servidor).
#   - Se compila con las mismas protecciones que usa Arch Linux para sus paquetes (FORTIFY_SOURCE,
#     protección de pila, CET, RELRO completo…) pero con -march=x86-64 para que el resultado sirva
#     en cualquier procesador x86-64.
#   - El aislamiento con bubblewrap se exige al configurar y se comprueba al terminar.
set -euo pipefail

DEFAULT_VERSION=2.54.5
PINNED_FPRS=(
    5AA3BC334FD7E3369E7C77B291C559DBE4C9123B # Adrián Pérez de Castro
    013A0127AC9C65B34FFA62526C1009B693975393 # Carlos García Campos
)

CLEAN=0
VERSION="$DEFAULT_VERSION"
for arg in "$@"; do
    case "$arg" in
        --clean) CLEAN=1 ;;
        [0-9]*.[0-9]*.[0-9]*) VERSION="$arg" ;;
        *) echo "argumento desconocido: $arg" >&2; exit 2 ;;
    esac
done
[[ "$VERSION" =~ ^[0-9]+\.[0-9]*[02468]\.[0-9]+$ ]] || {
    echo "solo versiones estables (número menor par): $VERSION" >&2; exit 2; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX="${WEBKIT_PREFIX:-$HOME/.local/opt/webkitgtk-catnet}"
NAME="webkitgtk-${VERSION}"
URL="https://webkitgtk.org/releases/${NAME}.tar.xz"
SRC="$PREFIX/src/$NAME"
BUILD="$PREFIX/build"
INSTALL="$PREFIX/install"
JOBS="${JOBS:-$(nproc)}"

for t in cmake ninja gperf ruby unifdef clang clang++ mold ccache curl gpg patch readelf; do
    command -v "$t" >/dev/null || { echo "falta la herramienta: $t" >&2; exit 1; }
done

(( CLEAN )) && rm -rf "$BUILD"

# --- Descarga y verificación -----------------------------------------------------------------
mkdir -p "$PREFIX/src"
TARBALL="$PREFIX/src/$NAME.tar.xz"
fetch() { # fetch URL DESTINO
    curl -fsSL --proto '=https' --tlsv1.2 --max-time 1800 -o "$2.part" "$1"
    mv "$2.part" "$2"
}
[[ -f "$TARBALL" ]] || { echo "== descargando $URL"; fetch "$URL" "$TARBALL"; }
fetch "$URL.asc" "$TARBALL.asc"
fetch "$URL.sums" "$TARBALL.sums"

GNUPGHOME="$(mktemp -d)"
export GNUPGHOME
trap 'rm -rf "$GNUPGHOME"' EXIT
gpg --batch --quiet --import "$REPO"/keys/*.asc 2>/dev/null
STATUS="$(gpg --batch --status-fd 1 --verify "$TARBALL.asc" "$TARBALL" 2>/dev/null || true)"
if ! grep -q '^\[GNUPG:\] GOODSIG ' <<<"$STATUS"; then
    echo "FIRMA NO VÁLIDA para $NAME.tar.xz:" >&2
    grep -E 'BADSIG|EXPKEYSIG|REVKEYSIG|NO_PUBKEY|ERRSIG|EXPSIG' <<<"$STATUS" >&2 || true
    echo "(si dice EXPKEYSIG, renovar keys/ desde keys.openpgp.org por huella)" >&2
    rm -f "$TARBALL"
    exit 1
fi
# Huella de la clave primaria: último campo de VALIDSIG.
SIGNER="$(awk '$2 == "VALIDSIG" {print $NF}' <<<"$STATUS")"
ok=0
for f in "${PINNED_FPRS[@]}"; do [[ "$SIGNER" == "$f" ]] && ok=1; done
(( ok )) || { echo "firmado por una clave no fijada: $SIGNER" >&2; exit 1; }
echo "== firma correcta ($SIGNER)"

EXPECTED="$(awk '/sha256sum:/ {print $2}' "$TARBALL.sums" | tail -1)"
echo "$EXPECTED  $TARBALL" | sha256sum -c --quiet - || { echo "suma SHA-256 incorrecta" >&2; exit 1; }

# --- Código limpio + parches -----------------------------------------------------------------
# Se vuelve a extraer si cambian los parches (sello con su hash).
PATCH_HASH="$( { cat "$REPO"/patches/*.patch 2>/dev/null || true; } | sha256sum | cut -d' ' -f1)"
if [[ ! -f "$SRC/.catnet-patches" || "$(cat "$SRC/.catnet-patches")" != "$PATCH_HASH" ]]; then
    echo "== extrayendo y aplicando parches"
    rm -rf "$SRC"
    # --touch: fecha actual en todos los archivos; si no, ninja no recompila lo que cambió al
    # quitar o cambiar un parche (tar restaura fechas antiguas, anteriores a los .o).
    tar --touch -xJf "$TARBALL" -C "$PREFIX/src"
    for p in "$REPO"/patches/*.patch; do
        [[ -e "$p" ]] || continue
        echo "   $(basename "$p")"
        if ! patch -d "$SRC" -p1 --forward --quiet --dry-run < "$p" >/dev/null; then
            echo "EL PARCHE NO ENCAJA en $VERSION: $(basename "$p")" >&2
            echo "Política: si es una actualización de seguridad, compilar sin él y arreglarlo después." >&2
            exit 3
        fi
        patch -d "$SRC" -p1 --forward --quiet < "$p"
    done
    echo "$PATCH_HASH" > "$SRC/.catnet-patches"
fi

# --- Configuración ---------------------------------------------------------------------------
# Protecciones como las de makepkg.conf de Arch, sin -march=native (el binario debe servir en
# cualquier x86-64). -g0: sin información de depuración (pendiente: símbolos aparte).
HARDEN="-march=x86-64 -mtune=generic -pipe -fno-plt -fexceptions \
-Wp,-D_FORTIFY_SOURCE=3 -Wformat -Werror=format-security \
-fstack-protector-strong -fstack-clash-protection -fcf-protection \
-fno-omit-frame-pointer -mno-omit-leaf-frame-pointer"
CFLAGS_ALL="$HARDEN"
CXXFLAGS_ALL="$HARDEN -Wp,-D_GLIBCXX_ASSERTIONS"
LDFLAGS_ALL="-fuse-ld=mold -Wl,-O1 -Wl,--sort-common -Wl,--as-needed -Wl,-z,relro -Wl,-z,now"

CMAKE_ARGS=(
    -DPORT=GTK
    -DCMAKE_BUILD_TYPE=Release
    -DCMAKE_C_FLAGS="$CFLAGS_ALL"
    -DCMAKE_CXX_FLAGS="$CXXFLAGS_ALL"
    -DCMAKE_C_FLAGS_RELEASE="-O2 -DNDEBUG -g0"
    -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG -g0"
    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++
    -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache
    -DCMAKE_EXE_LINKER_FLAGS="$LDFLAGS_ALL"
    -DCMAKE_SHARED_LINKER_FLAGS="$LDFLAGS_ALL"
    -DCMAKE_INSTALL_PREFIX="$INSTALL"
    -DCMAKE_INSTALL_LIBDIR=lib
    -DCMAKE_INSTALL_LIBEXECDIR=libexec
    -DCMAKE_INSTALL_RPATH="$INSTALL/lib"
    -DUSE_GTK4=OFF
    -DUSE_SOUP2=OFF
    -DENABLE_BUBBLEWRAP_SANDBOX=ON
    -DENABLE_DOCUMENTATION=OFF
    -DENABLE_INTROSPECTION=OFF
    -DENABLE_MINIBROWSER=OFF
    -DENABLE_WEBDRIVER=OFF
    -DENABLE_API_TESTS=OFF
    -DENABLE_SPEECH_SYNTHESIS=OFF
    -DUSE_LIBBACKTRACE=OFF
)
# Si cambian la versión o las opciones, se reconfigura desde cero.
CONFIG_HASH="$( (echo "$VERSION"; printf '%s\n' "${CMAKE_ARGS[@]}") | sha256sum | cut -d' ' -f1)"
if [[ ! -f "$BUILD/build.ninja" || "$(cat "$BUILD/.catnet-config" 2>/dev/null)" != "$CONFIG_HASH" ]]; then
    echo "== configurando $VERSION"
    rm -rf "$BUILD"
    cmake -S "$SRC" -B "$BUILD" -G Ninja "${CMAKE_ARGS[@]}"
    echo "$CONFIG_HASH" > "$BUILD/.catnet-config"
fi

# --- Compilación -----------------------------------------------------------------------------
echo "== compilando con $JOBS tareas ($(date +%H:%M))"
export CCACHE_DIR="$PREFIX/ccache"
ccache --max-size=8G >/dev/null
SECONDS=0
ninja -C "$BUILD" -j "$JOBS"
echo "== compilado en $((SECONDS / 60)) min"
ninja -C "$BUILD" install >/dev/null
echo "== instalado en $INSTALL"

# --- Comprobaciones de seguridad del resultado -----------------------------------------------
fail=0
check() { if eval "$2" >/dev/null; then echo "   ok  $1"; else echo "   MAL $1" >&2; fail=1; fi; }
LIB="$INSTALL/lib/libwebkit2gtk-4.1.so.0"
JSC="$INSTALL/lib/libjavascriptcoregtk-4.1.so.0"
echo "== comprobaciones"
check "bubblewrap activado" "grep '^ENABLE_BUBBLEWRAP_SANDBOX:BOOL=ON' '$BUILD/CMakeCache.txt'"
for f in "$LIB" "$JSC"; do
    b="$(basename "$f")"
    check "$b: RELRO completo" "readelf -lW '$f' | grep GNU_RELRO && readelf -dW '$f' | grep -E 'BIND_NOW|FLAGS.*NOW'"
    check "$b: pila no ejecutable" "readelf -lW '$f' | grep GNU_STACK | grep -v RWE"
    check "$b: FORTIFY_SOURCE" "readelf --dyn-syms -W '$f' | grep '__memcpy_chk'"
    check "$b: protección de pila" "readelf --dyn-syms -W '$f' | grep '__stack_chk'"
done
VH="$BUILD/WebKitGTK/DerivedSources/webkit/WebKitVersion.h"
check "versión compilada = $VERSION" "[[ \"\$(awk '/define WEBKIT_(MAJOR|MINOR|MICRO)_VERSION/ {gsub(/[()]/, \"\", \$3); printf \"%s.\", \$3}' '$VH')\" == '$VERSION.' ]]"
(( fail )) && { echo "ALGUNA COMPROBACIÓN FALLÓ: no usar esta compilación" >&2; exit 4; }
du -sh "$BUILD" "$INSTALL" "$CCACHE_DIR" 2>/dev/null || true
