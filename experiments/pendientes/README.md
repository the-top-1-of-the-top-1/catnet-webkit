# Experimentos pendientes

Parches que se probaron, no dieron un resultado claro y quedan aparcados para revisarlos más adelante.
No se aplican al compilar.

| Parche | Qué hace | Por qué está aparcado |
|---|---|---|
| `0001-memoria-procesos-ocultos-gtk.patch` | Cuando ninguna página de un proceso web se ve durante `CATNET_HIDDEN_CLEANUP_SECONDS` (120 s por defecto), libera memoria con la misma limpieza que Apple usa en Mac (idea del *memory reducer* de V8). Ficha en `docs/parches.md`. | Primera prueba (2.54.5, YouTube oculto): la limpieza salta a su hora y no da tirones, pero la memoria estable de la pestaña oculta queda igual con y sin parche (~720–750 MB). Pendiente: repetir con más tiempo oculta y con otras webs. |
