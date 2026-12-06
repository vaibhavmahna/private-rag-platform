#!/usr/bin/env bash
# Verifies NetworkPolicy isolation (test pod -> model service must time out)
# and prints recent hashed JSON audit logs from the Private RAG API pod.

set -euo pipefail

NAMESPACE="${1:-private-rag}"
RELEASE="${2:-private-rag}"

echo "=== 1. Checking Pod Security Admission labels on namespace '${NAMESPACE}' ==="
kubectl get namespace "${NAMESPACE}" -o jsonpath='{.metadata.labels}' && echo ""

echo ""
echo "=== 2. Determining active model service ==="
if kubectl get svc -n "${NAMESPACE}" "${RELEASE}-ollama" >/dev/null 2>&1; then
  TARGET_URL="http://${RELEASE}-ollama:11434/api/tags"
elif kubectl get svc -n "${NAMESPACE}" "${RELEASE}-llm" >/dev/null 2>&1; then
  TARGET_URL="http://${RELEASE}-llm:8000/health"
else
  echo "ERROR: Could not find ${RELEASE}-ollama or ${RELEASE}-llm service in ${NAMESPACE}." >&2
  exit 1
fi
echo "Target model endpoint: ${TARGET_URL}"

echo ""
echo "=== 3. Running PSS-restricted test pod to confirm direct model access TIMES OUT ==="
set +e
OUTPUT=$(kubectl run netpol-verify-pod -n "${NAMESPACE}" --rm -i --restart=Never \
  --image=curlimages/curl:8.11.1 \
  --overrides="{
    \"spec\": {
      \"automountServiceAccountToken\": false,
      \"securityContext\": {
        \"runAsNonRoot\": true,
        \"runAsUser\": 10001,
        \"seccompProfile\": {\"type\": \"RuntimeDefault\"}
      },
      \"containers\": [{
        \"name\": \"netpol-verify-pod\",
        \"image\": \"curlimages/curl:8.11.1\",
        \"command\": [\"curl\", \"--max-time\", \"5\", \"-fsS\", \"${TARGET_URL}\"],
        \"securityContext\": {
          \"allowPrivilegeEscalation\": false,
          \"readOnlyRootFilesystem\": true,
          \"capabilities\": {\"drop\": [\"ALL\"]}
        }
      }]
    }
  }" 2>&1)
RC=$?
set -e

if [ "${RC}" -ne 0 ]; then
  echo "PASS: Direct connection to model service was blocked/timed out (exit code ${RC})."
  echo "${OUTPUT}"
else
  echo "FAIL: Test pod reached the model service directly! Check NetworkPolicies." >&2
  echo "${OUTPUT}" >&2
  exit 1
fi

echo ""
echo "=== 4. Inspecting recent hashed JSON audit events from API logs ==="
kubectl logs -n "${NAMESPACE}" -l app.kubernetes.io/component=api --tail=30 \
  | grep '"event_type":"audit"' || echo "(No audit events emitted yet; send a chat query first.)"
