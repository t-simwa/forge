# Example usages

Forge is operated through the `forge` CLI and the `/forge` Kilo command.

```powershell
forge --json doctor
forge --json idea "A multi-tenant invoicing product" --name "Demo"
forge --json next "Demo"
forge --json docs "Demo" --format md,html,pdf
```

The `/forge` command protocol is in [`commands/forge.md`](../commands/forge.md).
