# Update service setup required

The Check for updates button reads `update_config.json`. It is intentionally not configured by default. To enable checks, publish a trusted HTTPS JSON manifest and set its URL in `manifest_url`.

Example manifest structure:

```json
{
  "version": "1.0.1",
  "download_url": "https://YOUR-TRUSTED-HOST/MT5_Auto_Trader_Build_1_0_1.zip",
  "sha256": "REPLACE_WITH_THE_REAL_SHA256_OF_THE_ZIP"
}
```

This build only checks the manifest. Do not enable unattended package installation until a separate updater implements hash/signature verification, backup, process shutdown, atomic file replacement, restart and rollback.
