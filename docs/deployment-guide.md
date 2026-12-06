# Production Deployment Guide (Terraform + Helm)

## 1. Build and Push the Application Container Image

Build the hardened container image and push it to your private registry (e.g., GHCR or Harbor):

```bash
docker build -t ghcr.io/<your-org>/private-rag-platform:1.0.0 ./app
docker push ghcr.io/<your-org>/private-rag-platform:1.0.0
```

## 2. Configure `terraform.tfvars`

```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
```

Edit `terraform/terraform.tfvars` with your cluster, registry, Ingress hostname, and Entra ID values:
- Keep `ingress_controller_namespace = "kube-system"` on RKE2.
- Set `use_cpu_mode = true` if deploying on CPU without an NVIDIA GPU (layers `helm/private-rag/values-cpu.yaml`), or `false` for GPU/vLLM.
- Keep `allow_model_internet_egress = true` on the **first** apply so the model pod can download `Qwen2.5` and embedding weights onto its PVC.

## 3. Export the 3 Secrets

Never write secrets into `terraform.tfvars`. Export them in your shell session:

```bash
export TF_VAR_postgres_password="$(openssl rand -base64 24)"
export TF_VAR_entra_client_secret="<your-entra-app-client-secret>"
export TF_VAR_oauth2_cookie_secret="$(python3 -c 'import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
```

## 4. Deploy with Terraform

```bash
cd terraform
terraform init
terraform plan
terraform apply
```

Wait for all pods in the `private-rag` namespace to become `Ready`:

```bash
kubectl get pods -n private-rag -w
```

Verify the TLS certificate issued by `cert-manager`:

```bash
kubectl get certificate -n private-rag
```

## 5. Lock Down Model Pod Internet Access (Air-Gap Mode)

Once the model weights are cached on the persistent volume and you have confirmed chat answers work:

1. In `terraform/terraform.tfvars`, change:
   ```hcl
   allow_model_internet_egress = false
   ```
2. Re-apply:
   ```bash
   terraform apply
   ```

This removes the outbound HTTPS rule from the `private-rag-models` NetworkPolicy (and sets `HF_HUB_OFFLINE=1` for vLLM / disables `postStart` pulls for Ollama), guaranteeing the model pods have zero internet egress.
