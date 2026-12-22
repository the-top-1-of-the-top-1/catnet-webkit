# Experimentos descartados

Parches que se probaron y no se usan. Se guardan para no repetir pruebas.

| Parche | Qué intentaba | Resultado |
|---|---|---|
| `0001-gstreamer-mse-max-buffer-size-gtk.patch` | Activar en GTK el tope de memoria para vídeo MSE (`MSE_MAX_BUFFER_SIZE`), que WebKit solo tenía en WPE | YouTube guarda ~50 MB de vídeo por minuto y el tope no llegaba a actuar; además el vídeo bajó a 720p. La memoria de una pestaña de YouTube no es el vídeo (< 1 MB), sino su JavaScript (~67 %). |
