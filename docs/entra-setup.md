# Microsoft Entra ID Setup Guide

This guide configures Microsoft Entra ID authentication and group-based authorization for the **Private RAG Platform** via `oauth2-proxy`.

## 1. Create Security Groups

In the **Microsoft Entra admin center** (`https://entra.microsoft.com`):

1. Navigate to **Identity -> Groups -> All groups -> New group**.
2. Create the standard staff users group:
   - **Group type:** Security
   - **Group name:** `rag-users`
   - **Members:** All staff permitted to sign in and query authorized documents.
   - Record its **Object ID** (UUID) for `entra_users_group`.
3. Create the document uploaders group:
   - **Group type:** Security
   - **Group name:** `rag-uploaders`
   - **Members:** Designated staff permitted to upload and delete documents.
   - Record its **Object ID** (UUID) for `entra_uploaders_group`.
4. *(Optional)* Create restricted topic groups (for example, `sec-ops` or `hr-confidential`) to test per-document group restrictions. Record their Object IDs when tagging restricted uploads in Entra ID mode.

## 2. Register the Application

1. Navigate to **Identity -> Applications -> App registrations -> New registration**.
2. Configure:
   - **Name:** `Private RAG Platform`
   - **Supported account types:** `Accounts in this organizational directory only (Single tenant)`
   - **Redirect URI:**
     - Platform: **Web**
     - URI: `https://<your-ingress-host>/oauth2/callback` (for example, `https://rag.internal.example.com/oauth2/callback`)
3. Click **Register**.
4. From the **Overview** blade, record:
   - **Application (client) ID** -> `entra_client_id`
   - **Directory (tenant) ID** -> `entra_tenant_id`

## 3. Create a Client Secret

1. Open **Certificates & secrets -> Client secrets -> New client secret**.
2. Add a description (e.g. `private-rag-oauth2-proxy`) and select an expiration period (e.g. 6 or 12 months).
3. Copy the secret **Value** immediately and store it in your password manager — export it later as `TF_VAR_entra_client_secret` (never commit it to git).

## 4. Configure the `groups` Token Claim

1. Open **Token configuration -> Add groups claim**.
2. Select **Security groups** (or **Groups assigned to the application** if users belong to > 200 groups to prevent Entra ID group overage).
3. Under **Customize token properties by type**, ensure **ID** token includes **Group ID** (Object IDs).
   - *Tip:* If you prefer group display names instead of UUIDs and your tenant syncs on-prem AD groups, select `sAMAccountName`; for cloud-only Entra ID security groups, Entra emits group **Object IDs** in the `groups` claim — use those exact Object IDs in `entra_users_group`, `entra_uploaders_group`, and document restriction fields.
4. Open **API permissions** and verify `Microsoft Graph -> User.Read` (Delegated) is present.
5. Open **Manifest** (or **Enterprise applications -> Private RAG Platform -> Properties**) and optionally set **Assignment required?** to **Yes**, then assign `rag-users` and `rag-uploaders` so unauthorized tenant users are blocked at Entra ID before reaching `oauth2-proxy`.

## 5. Wire Values into Terraform

Add the non-secret IDs to `terraform/terraform.tfvars`:

```hcl
entra_tenant_id       = "<Directory (tenant) ID>"
entra_client_id       = "<Application (client) ID>"
entra_users_group     = "<Object ID of rag-users>"
entra_uploaders_group = "<Object ID of rag-uploaders>"
```

Export the client secret and cookie secret before running Terraform:

```bash
export TF_VAR_entra_client_secret="<client-secret-value>"
export TF_VAR_oauth2_cookie_secret="$(python3 -c 'import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
```
