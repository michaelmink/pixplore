# create_thumbnails – gRPC Thumbnail Worker

Erzeugt JPEG-Thumbnails und gibt den erzeugten Pfad an den Controller zurück.

## Starten

```bash
python worker_thumbnails.py
```

Der gRPC-Server läuft auf Port `50052`. Der Worker schreibt nur die lokale Thumbnail-Datei; der Controller lädt sie nach GCS hoch und speichert Metadaten und Embeddings in der Delta-Tabelle.
