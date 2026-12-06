# GitHub Actions + Azure OIDC Terraform Pipeline Setup

This guide wires **passwordless GitHub Actions OIDC** to your `Plixa Sandbox Subscription` and existing remote state storage (`PA-Terraform / plixaterraformstaging`) so all infrastructure provisioning, app deployments, air-gap lockdowns, and future updates run through CI/CD pipelines.

---

## Pipeline Overview

| Workflow | File | Purpose |
| --- | --- | --- |
| **CI Security & Quality** | `.github/workflows/ci.yml` | Runs `ruff`, `pytest`, `helm lint --strict`, `terraform validate`, `Checkov`, and `Trivy` on every PR and push. |
| **Infra Deploy (Layer 1)** | `.github/workflows/infra-deploy.yml` | Runs `terraform plan` on PRs; manual `plan` / `apply` / `destroy` for Azure RKE2 VM + NSG + ACR via Azure OIDC + Blob remote state. |
| **App Release (Layer 2)** | `.github/workflows/app-release.yml` | Runs tests -> builds `linux/amd64` image -> Trivy scan -> pushes to ACR/GHCR -> opens ephemeral **JIT NSG rule** on TCP `6443` -> runs Terraform rolling Helm update -> closes JIT NSG rule (`if: always()`). |

---

## Step 1 — One-Time Azure Prep (Providers + Remote State Container)

```bash
# 1. Register required Azure resource providers
az provider register --namespace Microsoft.Compute
az provider register --namespace Microsoft.ContainerRegistry
az provider register --namespace Microsoft.DevTestLab

# 2. Create dedicated Terraform state blob container in your existing PA-Terraform account
az storage container create \
  --name tfstate-private-rag \
  --account-name plixaterraformstaging \
  --auth-mode login
```

---

## Step 2 — Create Passwordless Azure OIDC App for GitHub Actions

Replace `<GITHUB_USER_OR_ORG>` and `<REPO_NAME>` (e.g., `private-rag-platform`):

```bash
GITHUB_ORG="<GITHUB_USER_OR_ORG>"
GITHUB_REPO="private-rag-platform"
SUB_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)

# 1. Create Entra App Registration + Service Principal for GitHub Actions
APP_ID=$(az ad app create --display-name "gha-private-rag-terraform" --query appId -o tsv)
SP_OBJECT_ID=$(az ad sp create --id "$APP_ID" --query id -o tsv)

# 2. Grant least-privilege roles:
#    - Contributor on subscription (to create/manage rg-private-rag-rke2)
#    - Storage Blob Data Contributor on plixaterraformstaging (for Azure AD remote state locking)
az role assignment create \
  --assignee-object-id "$SP_OBJECT_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Contributor" \
  --scope "/subscriptions/${SUB_ID}"

STORAGE_ID=$(az storage account show -g PA-Terraform -n plixaterraformstaging --query id -o tsv)
az role assignment create \
  --assignee-object-id "$SP_OBJECT_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Storage Blob Data Contributor" \
  --scope "$STORAGE_ID"

# 3. Add OIDC Federated Credentials for GitHub Actions (no client secret needed!)
for ENTRY in \
  "main-branch:repo:${GITHUB_ORG}/${GITHUB_REPO}:ref:refs/heads/main" \
  "pull-requests:repo:${GITHUB_ORG}/${GITHUB_REPO}:pull_request" \
  "env-prod-infra:repo:${GITHUB_ORG}/${GITHUB_REPO}:environment:production-infra" \
  "env-production:repo:${GITHUB_ORG}/${GITHUB_REPO}:environment:production"; do
  NAME="${ENTRY%%:*}"
  SUBJECT="${ENTRY#*:}"
  az ad app federated-credential create --id "$APP_ID" --parameters "{
    \"name\": \"${NAME}\",
    \"issuer\": \"https://token.actions.githubusercontent.com\",
    \"subject\": \"${SUBJECT}\",
    \"audiences\": [\"api://AzureADTokenExchange\"]
  }"
done

echo "AZURE_CLIENT_ID=$APP_ID"
echo "AZURE_TENANT_ID=$TENANT_ID"
echo "AZURE_SUBSCRIPTION_ID=$SUB_ID"
```

---

## Step 3 — Push Repo to GitHub & Configure Environments / Secrets

1. Create two GitHub Environments under **Settings → Environments**:
   - `production-infra` *(optionally enable Required Reviewers before infra `apply`/`destroy`)*
   - `production` *(for app releases)*

2. Add **Repository Secrets** (**Settings → Secrets and variables → Actions → Secrets**):

| Secret | Value |
| --- | --- |
| `AZURE_CLIENT_ID` | Output `APP_ID` from Step 2 |
| `AZURE_TENANT_ID` | `27390b0c-3cd7-400d-b427-e71f5335594a` |
| `AZURE_SUBSCRIPTION_ID` | Output `SUB_ID` from Step 2 |
| `RKE2_SSH_PUBLIC_KEY` | Contents of `~/.ssh/id_ed25519.pub` |
| `RKE2_KUBECONFIG_B64` | Added in Step 5 after Layer 1 finishes (`base64 < ~/.kube/config \| tr -d '\n'`) |
| `POSTGRES_PASSWORD` | Strong random password (`openssl rand -base64 24`) |
| `ENTRA_CLIENT_SECRET` | Client secret from your Entra ID App Registration |
| `OAUTH2_COOKIE_SECRET` | `python3 -c 'import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'` |
| `ACR_PULL_USERNAME` | *(Only if `create_acr=true`)* AcrPull SP `appId` |
| `ACR_PULL_PASSWORD` | *(Only if `create_acr=true`)* AcrPull SP `password` |

3. Add **Repository Variables** (**Settings → Secrets and variables → Actions → Variables**):

| Variable | Value |
| --- | --- |
| `ADMIN_SOURCE_CIDR` | `<your-public-ip>/32` |
| `LETSENCRYPT_EMAIL` | Your email for Let's Encrypt TLS |
| `AZURE_LOCATION` | `canadacentral` |
| `AZURE_RESOURCE_GROUP` | `rg-private-rag-rke2` |
| `INGRESS_HOST` | *(Added after Step 4)* Output `fqdn` from Layer 1 |
| `ACR_NAME` | *(Added after Step 4 if ACR enabled)* Output `acr_name` |
| `ACR_LOGIN_SERVER` | *(Added after Step 4 if ACR enabled)* Output `acr_login_server` |
| `ENTRA_CLIENT_ID` | Entra ID App Registration Application (client) ID |
| `ENTRA_USERS_GROUP` | Object ID of `rag-users` group |
| `ENTRA_UPLOADERS_GROUP` | Object ID of `rag-uploaders` group |

---

## Step 4 — Run Layer-1 Pipeline (Provision Azure RKE2)

1. In GitHub → **Actions → Infra Deploy — Azure RKE2 (Terraform Layer 1)** → **Run workflow**:
   - First run `action: plan` to review every resource.
   - Then run `action: apply` (`use_spot_vm: true` for low cost!).
2. Copy the outputs printed in the GitHub Actions Job Summary (`fqdn`, `entra_redirect_uri`, `acr_login_server`, `fetch_kubeconfig_command`).
3. Wait ~3 minutes for cloud-init to finish bootstrapping RKE2 + `local-path` + `cert-manager`, then run the `fetch_kubeconfig_command` on your Mac and encode it into GitHub Secret `RKE2_KUBECONFIG_B64`:
   ```bash
   base64 < ~/.kube/config | tr -d '\n' | pbcopy
   ```

---

## Step 5 — Run Layer-2 Pipeline (Deploy App & Future Updates)

1. In GitHub → **Actions → App Release — Build, Scan & Deploy to RKE2 (Layer 2)** → **Run workflow** → `action: apply`.
2. Watch it run: `ruff` → `pytest` → `helm lint` → `docker build` → `Trivy scan` → push image → open JIT NSG rule → `terraform apply` → verify rollout → close JIT NSG rule!
3. Once initial Ollama models finish pulling on the cluster and chat works at `https://<your-fqdn>`, run **App Release** again with `action: airgap-lockdown` to disable model pod internet egress!
4. **Future updates:** Any push to `main` touching `app/`, `helm/`, or `terraform/*.tf` automatically builds, scans, pushes a new `sha-<commit>` image, and performs a rolling zero-downtime update on RKE2.
