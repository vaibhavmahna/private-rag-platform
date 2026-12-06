# Security Incident Response Playbook — RESTRICTED (SEC-IR-004)

Classification: Restricted (Upload with allowed group: `sec-ops`)
Owner: Security Operations Center (SOC)

## 1. Severity Classification
- **P1 (Critical):** Active ransomware, confirmed data exfiltration, or compromise of Entra ID Global Admin or RKE2 cluster control plane. Target response SLA: **15 minutes**.
- **P2 (High):** Suspicious lateral movement, unauthorized pod exec in production, or repeated prompt-injection probing against internal AI endpoints. Target response SLA: **1 hour**.

## 2. P1 Containment Steps
1. Open an incident bridge and assign an Incident Commander (IC) within 15 minutes.
2. Isolate affected Kubernetes workloads by applying the emergency `deny-all` NetworkPolicy in the impacted namespace rather than deleting pods (preserve volatile evidence first).
3. Revoke compromised Entra ID refresh tokens and rotate `oauth2-proxy` cookie secrets via Terraform.
4. Capture structured JSON audit logs (`kubectl logs -n private-rag -l app.kubernetes.io/component=api`) and verify SHA-256 event hashes.
5. Notify the Privacy Officer within 2 hours if regulated personal health information may be affected.

## 3. Synthetic PII Redaction Verification Fixture
The entries below are **synthetic test values** included solely to verify that the Private RAG Platform redacts personal identifiers automatically upon upload:
- Synthetic Contact Email: soc.incident.lead@example.org
- Synthetic On-Call Phone: +1 (416) 555-0199
- Synthetic Health Card (OHIP): 1234-567-890-AB
- Synthetic SIN: 046-454-286
- Synthetic Medical Record Number: MRN-9948271
