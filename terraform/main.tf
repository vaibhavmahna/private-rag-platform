resource "kubernetes_namespace_v1" "private_rag" {
  metadata {
    name = var.namespace
    labels = {
      "app.kubernetes.io/part-of"          = "private-rag-platform"
      "pod-security.kubernetes.io/enforce" = "restricted"
      "pod-security.kubernetes.io/audit"   = "restricted"
      "pod-security.kubernetes.io/warn"    = "restricted"
    }
  }
}

resource "kubernetes_secret_v1" "platform_secrets" {
  metadata {
    name      = "${var.release_name}-secrets"
    namespace = kubernetes_namespace_v1.private_rag.metadata[0].name
    labels = {
      "app.kubernetes.io/part-of" = "private-rag-platform"
    }
  }

  type = "Opaque"

  data = {
    "postgres-password"    = var.postgres_password
    "entra-client-secret"  = var.entra_client_secret
    "oauth2-cookie-secret" = var.oauth2_cookie_secret
  }
}

resource "kubernetes_secret_v1" "registry_pull_secret" {
  count = var.registry_server != "" && var.registry_username != "" ? 1 : 0

  metadata {
    name      = "${var.release_name}-registry-pull"
    namespace = kubernetes_namespace_v1.private_rag.metadata[0].name
    labels = {
      "app.kubernetes.io/part-of" = "private-rag-platform"
    }
  }

  type = "kubernetes.io/dockerconfigjson"

  data = {
    ".dockerconfigjson" = jsonencode({
      auths = {
        (var.registry_server) = {
          username = var.registry_username
          password = var.registry_password
          auth     = base64encode("${var.registry_username}:${var.registry_password}")
        }
      }
    })
  }
}

locals {
  helm_values_files = var.use_cpu_mode ? [
    file("${path.module}/../helm/private-rag/values.yaml"),
    file("${path.module}/../helm/private-rag/values-cpu.yaml"),
    ] : [
    file("${path.module}/../helm/private-rag/values.yaml"),
  ]

  runtime_overrides = {
    existingSecret   = kubernetes_secret_v1.platform_secrets.metadata[0].name
    storageClassName = var.storage_class_name

    app = {
      image = {
        repository     = var.app_image_repository
        tag            = var.app_image_tag
        pullSecretName = length(kubernetes_secret_v1.registry_pull_secret) > 0 ? kubernetes_secret_v1.registry_pull_secret[0].metadata[0].name : ""
      }
      authMode       = "proxy"
      usersGroup     = var.entra_users_group
      uploadersGroup = var.entra_uploaders_group
    }

    oauth2Proxy = {
      enabled = true
      entra = {
        tenantId      = var.entra_tenant_id
        clientId      = var.entra_client_id
        redirectUrl   = "https://${var.ingress_host}/oauth2/callback"
        allowedGroups = [var.entra_users_group, var.entra_uploaders_group]
      }
    }

    ingress = {
      enabled       = true
      host          = var.ingress_host
      clusterIssuer = var.cert_manager_cluster_issuer
    }

    networkPolicy = {
      enabled                    = true
      ingressControllerNamespace = var.ingress_controller_namespace
      allowModelInternetEgress   = var.allow_model_internet_egress

      ingressControllerPodSelector = {
        "app.kubernetes.io/name" = var.ingress_controller_namespace == "kube-system" ? "rke2-ingress-nginx" : "ingress-nginx"
      }
    }
  }
}

resource "helm_release" "private_rag" {
  name             = var.release_name
  namespace        = kubernetes_namespace_v1.private_rag.metadata[0].name
  chart            = "${path.module}/../helm/private-rag"
  create_namespace = false
  atomic           = true
  cleanup_on_fail  = true
  timeout          = 600

  values = concat(
    local.helm_values_files,
    [yamlencode(local.runtime_overrides)]
  )

  depends_on = [
    kubernetes_secret_v1.platform_secrets,
    kubernetes_secret_v1.registry_pull_secret,
  ]
}
