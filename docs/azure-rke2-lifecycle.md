# End-to-End Azure RKE2 Deployment & Complete DevSecOps Lifecycle

This guide covers the full lifecycle of deploying and operating the **Private RAG Platform** on **RKE2 in Microsoft Azure** (`Standard_B4ms`, 4 vCPU / 16 GB RAM, CPU Ollama `qwen2.5:3b` + `nomic-embed-text`) via **GitHub Actions + Azure OIDC + Remote Terraform State**.

## Architecture: Two-Layer Terraform Separation

1. **Layer 1 (`terraform/azure-rke2/`):** Provisions dedicated Resource Group `rg-private-rag-rke2`, VNet/Subnet, locked-down NSG (SSH `22` & K8s API `6443` restricted to `admin_source_cidr`), Static Public IP with Azure FQDN (`privaterag-xxxxxx.canadacentral.cloudapp.azure.com`), optional private ACR, nightly auto-shutdown schedule (`23:00` EST), and Ubuntu 24.04 VM bootstrapping **RKE2 + `local-path` StorageClass + `cert-manager` + Let's Encrypt ClusterIssuers**.
2. **Layer 2 (`terraform/`):** Provisions the `private-rag` namespace (Pod Security Admission `restricted`), Kubernetes secrets (Postgres, Entra ID, oauth2-proxy cookie, optional ACR pull secret), and deploys `helm/private-rag` with `values-cpu.yaml`.

## Lifecycle Phases

- **Day 0 (Bootstrap & Infra):** Follow [docs/github-actions-azure-pipeline.md](github-actions-azure-pipeline.md) to configure Azure OIDC + remote state (`PA-Terraform/plixaterraformstaging`) and run **Infra Deploy (`plan` → `apply`)**.
- **Day 1 (Identity & App Release):** Configure Microsoft Entra ID ([docs/entra-setup.md](entra-setup.md)) with the Layer-1 `entra_redirect_uri`, store `RKE2_KUBECONFIG_B64` and app secrets in GitHub, and run **App Release (`apply`)**.
- **Verification & Air-Gap:** Run `./scripts/verify-airgap.sh private-rag`, verify SSO + RBAC + PII redaction + prompt-injection blocking, then run **App Release (`airgap-lockdown`)** to disable model pod internet egress.
- **Day 2 (Updates, Rotation & Cost Control):**
  - **Rolling upgrades:** Open a PR → verify green CI → merge to `main` → **App Release** builds, Trivy-scans, pushes `sha-<commit>`, opens a temporary JIT NSG rule on `6443`, applies the Helm rolling update, and closes the JIT rule.
  - **Pause overnight / between sessions:** `az vm deallocate -g rg-private-rag-rke2 -n rke2-private-rag-01` (or rely on the `23:00` EST auto-shutdown). Resume with `az vm start` (Static IP & FQDN stay unchanged).
  - **Clean \$0 teardown:** Run **App Release (`destroy`)**, then **Infra Deploy (`destroy`)**.
