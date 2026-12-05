#!/usr/bin/env bash
# Deploy Panchayat AI to Cloud Run. Run from Cloud Shell:
#   bash <(curl -fsSL https://raw.githubusercontent.com/Tahleels/Panchayat-AI/dev/deploy/cloudrun.sh) <PROJECT_ID>
#
# Gemini runs through Vertex AI on the project's own billing (no free-tier caps, Google Search grounding
# works). The backend authenticates as the Cloud Run service account; no API key is stored anywhere.
set -euo pipefail

PROJECT="${1:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-asia-south1}"
BRANCH="${BRANCH:-dev}"
[ -n "$PROJECT" ] || { echo "usage: cloudrun.sh <PROJECT_ID>"; exit 1; }

say() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }

say "Project $PROJECT · region $REGION"
gcloud config set project "$PROJECT" >/dev/null
PN=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
API_URL="https://panchayat-api-$PN.$REGION.run.app"
WEB_URL="https://panchayat-web-$PN.$REGION.run.app"

say "Enabling APIs (first run takes a minute)"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  aiplatform.googleapis.com --quiet

say "Granting the build/runtime service account the roles it needs"
SA="$PN-compute@developer.gserviceaccount.com"
for ROLE in roles/run.builder roles/serviceusage.serviceUsageConsumer roles/logging.logWriter \
            roles/artifactregistry.writer roles/storage.objectViewer roles/aiplatform.user; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" \
    --role="$ROLE" --condition=None --quiet >/dev/null && echo "  $ROLE" || echo "  (could not grant $ROLE)"
done
echo "  waiting 60s for permissions to propagate"; sleep 60

say "Finding Gemini models this project can use"
TOKEN=$(gcloud auth print-access-token)
probe() {
  curl -s -o /dev/null -w '%{http_code}' -X POST \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    "https://aiplatform.googleapis.com/v1/projects/$PROJECT/locations/global/publishers/google/models/$1:generateContent" \
    -d '{"contents":[{"role":"user","parts":[{"text":"Reply with OK"}]}]}'
}
MODEL=""; LITE=""
for m in gemini-3.6-flash gemini-3.8-flash gemini-3-flash-preview gemini-3.5-flash gemini-2.5-flash; do
  c=$(probe "$m"); echo "  $m -> $c"
  if [ "$c" = 200 ]; then MODEL=$m; break; fi
done
for m in gemini-3.5-flash-lite gemini-3.1-flash-lite gemini-2.5-flash-lite; do
  c=$(probe "$m"); echo "  $m -> $c"
  if [ "$c" = 200 ]; then LITE=$m; break; fi
done
[ -n "$MODEL" ] || { echo "No Gemini model answered. Check that Vertex AI is enabled and billing is active."; exit 1; }
FALLBACKS="[]"; [ -n "$LITE" ] && FALLBACKS="[\"$LITE\"]"
echo "  using $MODEL (fallback: ${LITE:-none})"

say "Fetching the code ($BRANCH)"
WORK=$(mktemp -d)
git clone -q --depth 1 -b "$BRANCH" https://github.com/Tahleels/Panchayat-AI.git "$WORK/repo"
cd "$WORK/repo"

say "Deploying the backend (builds in Cloud Build, ~4 min)"
cat > "$WORK/api-env.yaml" <<EOF
ENV: "dev"
FAKE_LLM: "0"
BACKEND: "memory"
GOOGLE_GENAI_USE_VERTEXAI: "TRUE"
GOOGLE_CLOUD_PROJECT: "$PROJECT"
GOOGLE_CLOUD_LOCATION: "global"
MODEL_REASONING: "$MODEL"
MODEL_FAST: "$MODEL"
MODEL_STRUCTURED: "$MODEL"
MODEL_FALLBACKS: '$FALLBACKS'
MODEL_RPM: "60"
MERGE_GROUNDED_TURNS: "auto"
CACHE_DB_PATH: "/tmp/panchayat_cache.db"
CORS_ORIGINS: '["$WEB_URL"]'
EOF
gcloud run deploy panchayat-api --source backend --region "$REGION" --quiet \
  --allow-unauthenticated --env-vars-file "$WORK/api-env.yaml" \
  --cpu 2 --memory 2Gi --no-cpu-throttling --min-instances 1 --max-instances 1 \
  --concurrency 80 --timeout 3600

say "Deploying the website (~5 min)"
printf 'NEXT_PUBLIC_API_URL=%s\n' "$API_URL" > apps/web/.env.production
gcloud run deploy panchayat-web --source apps/web --region "$REGION" --quiet \
  --allow-unauthenticated --cpu 1 --memory 1Gi --min-instances 1 --max-instances 3 --timeout 300

say "Checking"
curl -fsS "$API_URL/healthz" && echo
curl -fsS -o /dev/null -w "website: HTTP %{http_code}\n" "$WEB_URL"

say "Done"
echo "  Website : $WEB_URL"
echo "  API     : $API_URL   (docs: $API_URL/docs)"
