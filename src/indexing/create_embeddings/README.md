# create_embeddings – gRPC Worker für BLIP2-Embeddings

gRPC-basierter Worker, der BLIP2-Embeddings aus Bildern generiert und an den Controller zurückgibt. Unterstützt horizontale Skalierung via `dns:///` + round-robin.

## Voraussetzungen

- Python 3.10+
- GPU empfohlen (läuft auch auf CPU, aber deutlich langsamer)

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Protobuf-Dateien generieren

```bash
python -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. service.proto
```

## Worker starten

```bash
python worker_embeddings.py
```

Der Server läuft auf Port 50053 und liefert das Embedding über gRPC.

## Skalierung

Im Docker Compose mit mehreren Replicas betreiben:

```yaml
worker_embeddings:
  build: ./src/indexing/create_embeddings
  deploy:
    replicas: 5
  ports:
    - "50053-50057:50053"
```

Der Controller nutzt im Compose-Netz `dns:///worker_embeddings:50053`. Da pro Request ein neuer Kanal geöffnet wird, verteilen sich die Requests über die DNS-Auflösung auf die Replicas (kein explizites round-robin). Von außerhalb (z.B. Controller im Debugger) ist über `localhost:50053` nur eine Replica erreichbar.

## Architektur

```
Controller (gRPC) → N × EmbeddingWorker (Port 50053) → Controller → Delta-Tabelle
```

Der Worker:
1. Empfängt einen Image-Pfad per gRPC (`ProcessTask`)
2. Generiert ein 256-dimensionales BLIP2-Embedding (ViT-G + Q-Former)
3. Gibt das Embedding an den Controller zurück
4. Der Controller schreibt das vollständige Bildresultat in die Delta-Tabelle
