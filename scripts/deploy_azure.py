"""Create or update the PayCare container app on Azure Container Apps (Consumption plan).

Reads configuration and secrets from the repo's .env (git-ignored) and never prints secrets.
Prerequisites: `az login`, image pushed to ACR (see docs/03-DEPLOY-AZURE.md).

  python scripts/deploy_azure.py --image paycare:v1
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
AZ = shutil.which("az") or shutil.which("az.cmd") or "az"


def env() -> dict[str, str]:
    out = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def az(*args: str, capture: bool = True) -> str:
    r = subprocess.run([AZ, *args], capture_output=True, text=True)
    if r.returncode != 0:
        # stderr from az never contains our secret values (they are passed as arguments only)
        sys.exit(f"az {' '.join(args[:3])} … failed:\n{r.stderr.strip()[-1500:]}")
    return r.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True, help="tag in the registry, e.g. paycare:v1")
    ap.add_argument("--app", default="paycare")
    a = ap.parse_args()
    e = env()
    rg, acr = e["AZURE_RG"], e["AZURE_ACR"]
    server = f"{acr}.azurecr.io"
    image = f"{server}/{a.image}"
    acr_pw = json.loads(az("acr", "credential", "show", "-n", acr))["passwords"][0]["value"]

    env_vars = [
        "DATABASE_URL=secretref:db-url", "LLM_API_KEY=secretref:llm-key",
        f"LLM_PROVIDER={e['LLM_PROVIDER']}", f"LLM_BASE_URL={e['LLM_BASE_URL']}",
        f"EXTRACT_TEXT_MODEL={e['EXTRACT_TEXT_MODEL']}", f"EXTRACT_VISION_MODEL={e['EXTRACT_VISION_MODEL']}",
        "WORKER_ENABLED=true",
    ]
    secrets = [f"db-url={e['AZURE_DATABASE_URL']}", f"llm-key={e['LLM_API_KEY']}"]
    # az on Windows is a .cmd batch file: cmd.exe metacharacters would truncate the command line.
    bad = [s.split("=", 1)[0] for s in secrets + env_vars if any(ch in s for ch in "&|<>^%")]
    if bad:
        sys.exit(f"Values for {bad} contain cmd.exe metacharacters (& | < > ^ %); remove them (e.g. drop "
                 "'&channel_binding=require' from the database URL) and retry.")

    exists = subprocess.run([AZ, "containerapp", "show", "-g", rg, "-n", a.app], capture_output=True).returncode == 0
    if not exists:
        print(f"Creating container app {a.app} from {image} …")
        az("containerapp", "create", "-g", rg, "-n", a.app, "--environment", "paycare-env",
           "--image", image, "--registry-server", server, "--registry-username", acr, "--registry-password", acr_pw,
           "--target-port", "8000", "--ingress", "external", "--min-replicas", "0", "--max-replicas", "1",
           "--cpu", "1.0", "--memory", "2.0Gi", "--secrets", *secrets, "--env-vars", *env_vars)
    else:
        print(f"Updating container app {a.app} to {image} …")
        az("containerapp", "secret", "set", "-g", rg, "-n", a.app, "--secrets", *secrets)
        az("containerapp", "update", "-g", rg, "-n", a.app, "--image", image, "--set-env-vars", *env_vars)
    fqdn = az("containerapp", "show", "-g", rg, "-n", a.app, "--query", "properties.configuration.ingress.fqdn",
              "-o", "tsv").strip()
    print(f"URL: https://{fqdn}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
