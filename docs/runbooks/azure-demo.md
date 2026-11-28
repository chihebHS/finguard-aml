# Runbook: Azure demo deployment

Goal: deploy the alert API on Azure, seed it with data, show it, measure the cost, and
destroy everything. Allow about 1 hour the first time. Commands are PowerShell.

## 0. Prerequisites (once)

```powershell
winget install --id Microsoft.AzureCLI -e
winget install --id Hashicorp.Terraform -e
az login                                   # opens the browser
az account show --query "{name:name, id:id}"
```

### Workstations with HTTPS-inspecting antivirus (ops container)

Some antivirus products (here: Avast Web Shield) replace every TLS certificate with their
own. Browsers trust it, but the Azure CLI, Terraform, the Azure SDKs and delta-rs ship
their own trust stores and fail. Traffic from the Docker VM is not intercepted, so run
every cloud step from the ops container (FinGuard CLI + Azure CLI + Terraform):

```powershell
docker build -t finguard-ops -f infra/ops/Dockerfile .
# sign in with a device code (enter it at https://login.microsoft.com/device)
docker run --rm -it -v finguard-azure:/root/.azure finguard-ops az login --use-device-code
# then work inside the toolbox; the repository is mounted, credentials stay in the volume
docker run --rm -it -v "${PWD}:/work" -v "${PWD}\src:/app/src" -v finguard-azure:/root/.azure finguard-ops
```

The model is exported on the host first (`uv run finguard export-model --out models/champion`),
then published from the container (`finguard export-model --from-dir models/champion`).
MLflow's local store holds Windows paths. Remove the credentials afterwards:
`docker volume rm finguard-azure`.

`az login` must find at least one subscription. Azure for Students credit has to be
activated first (azure.microsoft.com/free/students, student status verified with the
school e-mail); a Microsoft account without it reports "No subscriptions found".

## 1. Variables

```powershell
cd infra/terraform/envs/azure
Copy-Item demo.tfvars.example demo.tfvars   # git-ignored: put your e-mail and image here
```

`image` is the image published by the `image` workflow (`ghcr.io/<user>/finguard-aml:latest`,
package set to public). You can also build and push it yourself.

## 2. Deploy

```powershell
$env:ARM_SUBSCRIPTION_ID = az account show --query id -o tsv
terraform init
terraform plan -var-file=demo.tfvars -out=tfplan   # review: about 15 resources
terraform apply tfplan
```

The first API revision cannot load a model yet (step 3). `/health` still answers, and
`/model` returns 503 until the model is published.

## 3. Seed the lake from the laptop

Your `az login` identity has *Storage Blob Data Contributor* on the lake (granted by
Terraform), so the CLI writes to ADLS directly.

```powershell
cd ../../../..   # repository root
$env:FINGUARD_ENV = "azure"
$env:FINGUARD_STORAGE__ACCOUNT_NAME = terraform -chdir=infra/terraform/envs/azure output -raw storage_account
$env:FINGUARD_STREAMING__EVENTHUBS_NAMESPACE = "disabled"
$env:FINGUARD_STREAMING__EVENTHUBS_CONNECTION_STRING = "disabled"

uv run finguard sample --rows 50000 --out data/raw/demo_Trans.csv
uv run finguard ingest-batch data/raw/demo_Trans.csv
uv run finguard ingest-patterns data/raw/demo_Patterns.txt
uv run finguard run-pipeline

# publish the local champion (read from local MLflow) to the Azure lake
$env:FINGUARD_ML__TRACKING_URI = "sqlite:///mlflow.db"
uv run finguard export-model --out az://models/champion
uv run finguard score --no-publish
uv run finguard monitor
```

Then restart the API so it loads the model:

```powershell
az containerapp revision restart -g rg-finguard-dev -n ca-finguard-dev-api `
  --revision (az containerapp revision list -g rg-finguard-dev -n ca-finguard-dev-api --query "[0].name" -o tsv)
```

## 4. Show it

```powershell
$api = terraform -chdir=infra/terraform/envs/azure output -raw api_url
$key = terraform -chdir=infra/terraform/envs/azure output -raw api_key
Invoke-RestMethod "$api/health"
Invoke-RestMethod "$api/alerts?date=2022-09-09&limit=5" -Headers @{ "X-API-Key" = $key }
Start-Process "$api/docs"
```

Optional SAR copilot: store your LLM key in Key Vault yourself, then re-apply.

```powershell
az keyvault secret set --vault-name <kv name> --name copilot-api-key --value <your key>
terraform -chdir=infra/terraform/envs/azure apply -var-file=demo.tfvars -var enable_copilot=true
```

Optional streaming: re-apply with `-var enable_eventhubs=true` (billed hourly) and use
`finguard produce` / `finguard consume` with the Event Hubs settings.

## 5. Measure and destroy

```powershell
# costs appear in Cost Management after 8-24 h; record them in docs/cost.md
terraform -chdir=infra/terraform/envs/azure destroy -var-file=demo.tfvars
az group exists -n rg-finguard-dev      # must print false
```

## CI identity (optional, for the `deploy` workflow)

The workflow signs in with OpenID Connect: no secret in GitHub.

```powershell
$app = az ad app create --display-name finguard-github-deploy | ConvertFrom-Json
az ad sp create --id $app.appId
# trust only the "azure-demo" environment of this repository
az ad app federated-credential create --id $app.appId --parameters '{
  "name": "github-azure-demo",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:<user>/finguard-aml:environment:azure-demo",
  "audiences": ["api://AzureADTokenExchange"] }'
$sub = az account show --query id -o tsv
az role assignment create --assignee $app.appId --role Contributor --scope /subscriptions/$sub
az role assignment create --assignee $app.appId --role "Role Based Access Control Administrator" `
  --scope /subscriptions/$sub   # Terraform creates role assignments
```

Remote state: a storage account with a `tfstate` container (Entra ID auth). Then
set the repository variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`,
`AZURE_SUBSCRIPTION_ID`, `TFSTATE_RG`, `TFSTATE_ACCOUNT`, `BUDGET_START` and
`ALERT_EMAILS` (HCL list, e.g. `["you@example.com"]`), and add a required reviewer on the
`azure-demo` environment.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `/model` returns 503 | model not published yet (step 3), or the revision was not restarted |
| 403 on storage from the laptop | RBAC propagation takes up to 5 minutes after `apply` |
| Key Vault name already in use | soft-deleted vault from a previous demo: `az keyvault purge -n <name>` |
| Budget e-mails not received | budgets evaluate a few times a day; check spam |
| `Failed to load plugin schemas` / `x509: certificate signed by unknown authority` | an antivirus inspecting HTTPS also intercepts Terraform's local TLS link to its providers. Run Terraform in its container (below) |
| Provider plugin reaches the wrong process | providers listen from port 10000, which Azurite also uses: stop Azurite (`docker stop finguard-azurite-1`) or use the container |

Terraform in a container (the working directory is mounted, local state stays on disk):

```powershell
docker run --rm -it -v "${PWD}\infra\terraform:/tf" -w /tf/envs/azure `
  -v "$HOME\.azure:/root/.azure" -e ARM_SUBSCRIPTION_ID=$env:ARM_SUBSCRIPTION_ID `
  hashicorp/terraform:1.9.8 plan -var-file=demo.tfvars
```

The image has no Azure CLI. For `plan` / `apply`, sign in with a service principal
(`ARM_CLIENT_ID`, `ARM_CLIENT_SECRET`, `ARM_TENANT_ID`), or run Terraform on a machine
without HTTPS inspection, such as the `deploy` workflow.
