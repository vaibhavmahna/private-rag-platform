# Internal IT & Information Security Policy (IT-SEC-001)

Effective Date: January 1, 2026
Owner: Information Security Office
Audience: All Staff

## 1. Authentication & Multi-Factor Authentication (MFA)
- All corporate accounts authenticate via Microsoft Entra ID single sign-on (SSO).
- Phishing-resistant MFA (FIDO2 hardware security key or Microsoft Authenticator number matching) is mandatory for all staff, contractors, and privileged accounts.
- Passwords must be at least 16 characters long when passwordless sign-in is unavailable, and password reuse across the last 24 passwords is blocked.
- Legacy SMS and voice-call MFA methods are disabled across the tenant.

## 2. Endpoint Encryption & Patching
- All corporate laptops must enforce full-disk encryption (BitLocker on Windows, FileVault on macOS) with recovery keys escrowed in Intune.
- Critical security patches (CVSS >= 9.0) must be applied within 48 hours of release; High severity patches within 7 days; Medium patches within 30 days.
- USB mass storage devices are blocked by endpoint policy unless an exception is approved in writing by the CISO.

## 3. Data Handling & AI Tools
- Staff must never paste internal documents, source code, health records, or personal identifiers into public consumer AI tools.
- Only the self-hosted Private RAG Platform hosted inside the corporate network is approved for querying internal policy and operational documents.
- Confidential files must be tagged with their authorized Entra ID security groups during upload.
