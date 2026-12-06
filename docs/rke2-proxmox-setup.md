# RKE2 on Proxmox Cluster Setup

This guide prepares an RKE2 Kubernetes cluster running on Proxmox VMs with a StorageClass, `cert-manager`, and `ingress-nginx` ready for the **Private RAG Platform**.

## 1. Recommended VM Sizing (Proxmox)

- **CPU-only mode (`values-cpu.yaml` / Ollama Qwen2.5 3B):**
  - 1+ RKE2 node: 8 vCPU, 16 GB RAM, 80 GB disk (Ubuntu 24.04 LTS or Rocky Linux 9).
- **GPU mode (`values.yaml` / vLLM Qwen2.5 7B):**
  - 1+ RKE2 node with PCIe GPU passthrough (16–24 GB VRAM), 8+ vCPU, 32 GB RAM, 120 GB disk, plus the NVIDIA Container Toolkit and `nvidia-device-plugin`.

## 2. Install RKE2

On the server node:

```bash
curl -sfL https://get.rke2.io | sudo sh -
sudo systemctl enable --now rke2-server.service
```

Configure `kubectl` access:

```bash
mkdir -p ~/.kube
sudo cp /etc/rancher/rke2/rke2.yaml ~/.kube/config
sudo chown "$(id -u):$(id -g)" ~/.kube/config
export PATH=$PATH:/var/lib/rancher/rke2/bin
kubectl get nodes
```

> **Important RKE2 Note:** RKE2 deploys its bundled `rke2-ingress-nginx` controller inside the **`kube-system`** namespace (not `ingress-nginx`). Always set:
> ```yaml
> networkPolicy:
>   ingressControllerNamespace: kube-system
> ```
> (This is already the default in `terraform/variables.tf` and `terraform/terraform.tfvars.example`.)

## 3. Install a StorageClass

For a single-node or multi-node Proxmox lab, install either **Longhorn** or Rancher's **local-path-provisioner**:

```bash
# Option A: Longhorn (recommended for multi-node Proxmox)
helm repo add longhorn https://charts.longhorn.io
helm repo update
helm upgrade --install longhorn longhorn/longhorn \
  --namespace longhorn-system --create-namespace

# Option B: local-path-provisioner (lightweight single-node lab)
kubectl apply -f https://raw.githubusercontent.com/rancher/local-path-provisioner/v0.0.30/deploy/local-path-storage.yaml
```

Verify a StorageClass is available:

```bash
kubectl get storageclass
```

## 4. Install `cert-manager`

```bash
helm repo add jetstack https://charts.jetstack.io
helm repo update
helm upgrade --install cert-manager jetstack/cert-manager \
  --namespace cert-manager --create-namespace \
  --set crds.enabled=true
```

Create a `ClusterIssuer` (either ACME Let's Encrypt or an internal CA for fully private networks):

```yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-prod
spec:
  acme:
    email: platform-ops@example.com
    server: https://acme-v02.api.letsencrypt.org/directory
    privateKeySecretRef:
      name: letsencrypt-prod-key
    solvers:
      - http01:
          ingress:
            class: nginx
```

Verify pods are healthy before deploying the Private RAG Platform:

```bash
kubectl get pods -n cert-manager
kubectl get pods -n kube-system | grep ingress-nginx
```
