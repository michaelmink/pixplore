# Pixplore - Cloud Run Deployment

Deployt frontend, text2vec, ChromaDB und java-api als getrennte Cloud-Run-Services.

## Architektur

```text
Frontend (IAM-geschuetzt, pixplore.org)
  |-- ID-Token -> text2vec (nur Frontend-SA)
  |-- ID-Token -> chromadb (Frontend-SA und konfigurierter Benutzer)
  `-- ID-Token -> java-api (nur Frontend-SA) -> streamt Originale aus pCloud

ChromaDB
  |-- skaliert auf 0 Instanzen
  |-- liest die Delta-Tabelle gs://<bucket>/tables/images beim Start
  `-- baut den Suchindex lokal unter /tmp/chroma auf
```

Die Delta-Tabelle ist die persistente Quelle der Bilddaten. ChromaDB ist ein temporaerer Suchindex und schreibt nicht in den GCS-Bucket.

## Voraussetzungen

- Pulumi CLI und Python installiert
- `gcloud` authentifiziert
- Cloud Run API, Artifact Registry API und Cloud Storage API aktiviert
- Docker verfuegbar fuer den Image-Build

## Setup

```bash
cd pulumi/cloud_run
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
pulumi login --local
pulumi stack init prod
pulumi config set gcp:project pixplore-503406
pulumi config set gcp:region europe-west1
pulumi config set registry-region europe-west3
pulumi config set bucket-name pixplore-bucket
pulumi config set admin-email deine-adresse@example.com
pulumi config set partner-email partner@example.com
pulumi config set --secret pcloud-username deine-pcloud-mail
pulumi config set --secret pcloud-password 'dein-pcloud-passwort'
```

`admin-email` und `partner-email` erhalten `roles/run.invoker` auf das Frontend. `admin-email` erhält zusätzlich Zugriff auf ChromaDB für authentifizierte Laptop-Zugriffe.

### pCloud-Credentials

- `--secret` speichert die Werte verschluesselt in `Pulumi.prod.yaml` (Schluessel = `PULUMI_CONFIG_PASSPHRASE`); die Datei kann committet werden.
- Pulumi legt daraus Secrets `pcloud-username` / `pcloud-password` im Secret Manager an.
- Nur der Service-Account `pixplore-java-api` hat `secretAccessor`; Cloud Run injiziert die Secrets als Env-Variablen.
- Die java-api ist nicht oeffentlich: nur die Frontend-SA hat `roles/run.invoker`.
- Passwort aendern: `pulumi config set --secret pcloud-password ...` und `pulumi up` (neue Secret-Version, neue Revision).

## Deployen

```bash
pulumi preview
pulumi up
pulumi stack output
```

Die Outputs enthalten URLs fuer Frontend, ChromaDB, text2vec und java-api.

Das Frontend läuft in `europe-west1`, weil Google Cloud Run dort Domain-Mappings unterstützt. Die Container-Images liegen weiterhin in der bestehenden Artifact Registry in `europe-west3`.

## Katalog veroeffentlichen

Der lokale Controller schreibt direkt nach GCS: Thumbnails nach `gs://pixplore-bucket/thumbnails/`, Katalogzeilen per `merge` in die Delta-Tabelle `gs://pixplore-bucket/tables/images`. Ein manueller Sync ist nicht nötig.

Damit eine bereits laufende Instanz den neuen Stand lädt, eine neue Cloud-Run-Revision erzwingen:

```bash
pulumi config set catalog-version "$(date -u +%Y%m%dT%H%M%SZ)"
pulumi up
```

Die neue Revision liest beim Start die neueste Version der Delta-Tabelle und erzeugt den lokalen Index neu. Ohne diese neue Revision kann eine bereits laufende Instanz weiterhin den alten Index bedienen.

## Laptop-Zugriff auf ChromaDB

```bash
TOKEN=$(gcloud auth print-identity-token)
curl -H "Authorization: Bearer $TOKEN" \
  "$(pulumi stack output chromadb_url)/api/v2/heartbeat"
```

## Ressourcen

| Service | Skalierung | Persistenz |
|---|---:|---|
| frontend | 0-2 | GCS read-only fuer Bilder/Thumbnails, IAM-restricted |
| text2vec | 0-2 | stateless |
| chromadb | 0-1 | Delta-Tabelle in GCS, Index in `/tmp` |
| java-api | 0-1 | stateless, pCloud-Credentials aus Secret Manager |
