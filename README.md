# Claude agent on Google Kubernetes Engine

A small order-support agent built with the Claude Agent SDK. You send it a
question over HTTP, it looks up the order with a tool, and it returns an answer.

| File | What it does |
|---|---|
| `app.py` | The tool, the agent and the API |
| `requirements.txt` | Python packages, with fixed versions |
| `Dockerfile` | Builds the container |
| `k8s.yaml` | Runs it on Kubernetes, private to the cluster |
| `.github/workflows/deploy.yml` | Deploys on every push to `main` |

Run all commands from this folder, in bash or zsh.

## 1. Run it in Docker

Get an API key from the Claude Console, then:

```bash
export ANTHROPIC_API_KEY="your-key"
export API_TOKEN="$(openssl rand -hex 32)"

docker build -t claude-agent .
docker run --rm -d --name claude-agent -p 8080:8080 \
  -e ANTHROPIC_API_KEY -e API_TOKEN claude-agent

curl -X POST http://localhost:8080/ask \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question": "Where is order A100?"}'
```

The reply looks like this. The wording and numbers will vary:

```json
{"answer": "Order A100 has shipped and arrives Friday.", "turns": 2, "cost_usd": 0.01}
```

`cost_usd` is the SDK's estimate, not your bill. If something fails, run
`docker logs claude-agent`. Stop it with `docker stop claude-agent`.

## 2. Push the image to Google Cloud

Change the first two lines to match your setup:

```bash
export PROJECT_ID="your-project"
export REGION="us-west1"
export IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/agents/claude-agent:v1"

gcloud config set project "$PROJECT_ID"
gcloud services enable artifactregistry.googleapis.com \
  cloudbuild.googleapis.com container.googleapis.com
gcloud artifacts repositories create agents \
  --repository-format=docker --location="$REGION"
gcloud builds submit --tag "$IMAGE"
```

## 3. Deploy to the cluster

Skip the first command if you already have a cluster. A cluster costs money
while it is running.

```bash
gcloud container clusters create-auto agents --region "$REGION"
gcloud container clusters get-credentials agents --region "$REGION"

kubectl create secret generic claude-agent-secrets \
  --from-literal=ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  --from-literal=API_TOKEN="$API_TOKEN"

sed "s|IMAGE_URL|$IMAGE|" k8s.yaml | kubectl apply -f -
kubectl rollout status deployment/claude-agent
```

## 4. Call it

From your computer, open a tunnel in one terminal:

```bash
kubectl port-forward service/claude-agent 8081:80
```

Then, in the terminal where `API_TOKEN` is set:

```bash
curl -X POST http://localhost:8081/ask \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question": "Where is order A101?"}'
```

Other apps in the same cluster and namespace can call `http://claude-agent/ask`.

To call it from the internet, add a GKE Gateway or Ingress with HTTPS first.
Don't just change the Service to `LoadBalancer`: that would send your token
unencrypted.

## 5. Deploy automatically with GitHub Actions

`.github/workflows/deploy.yml` builds, checks and deploys the agent on every
push to `main`. Do steps 2 and 3 once by hand first, because the workflow needs
the image repository, the cluster and the `claude-agent-secrets` secret.

The files in this folder must sit at the top level of your GitHub repository.
GitHub signs in with Workload Identity Federation, so no Google key is stored.
Your Anthropic key stays in the cluster and never goes to GitHub.

**Set up Google Cloud, once.** Use the terminal where `PROJECT_ID` and `REGION`
are set, and check the first three lines. `CLUSTER_LOCATION` is your cluster's
region or zone:

```bash
export REPO="selva-tech/sjfit-runner-agent"
export CLUSTER="agents"
export CLUSTER_LOCATION="$REGION"
export SA="github-deployer@$PROJECT_ID.iam.gserviceaccount.com"
export PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
export POOL="projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github"

gcloud services enable iamcredentials.googleapis.com sts.googleapis.com

# The account GitHub deploys with
gcloud iam service-accounts create github-deployer
gcloud artifacts repositories add-iam-policy-binding agents \
  --location="$REGION" --member="serviceAccount:$SA" \
  --role="roles/artifactregistry.writer"
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$SA" --role="roles/container.developer" \
  --condition=None

# Trust only this repository, and only its main branch
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc claude-agent \
  --location=global --workload-identity-pool=github \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition="assertion.repository == '$REPO' && assertion.ref == 'refs/heads/main'"
gcloud iam service-accounts add-iam-policy-binding "$SA" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/$POOL/attribute.repository/$REPO"
```

**Tell GitHub where to deploy.** This uses the GitHub CLI. You can also add the
same variables under Settings > Secrets and variables > Actions > Variables:

```bash
gh variable set GCP_PROJECT_ID --repo "$REPO" --body "$PROJECT_ID"
gh variable set GCP_REGION --repo "$REPO" --body "$REGION"
gh variable set GKE_CLUSTER --repo "$REPO" --body "$CLUSTER"
gh variable set GKE_LOCATION --repo "$REPO" --body "$CLUSTER_LOCATION"
gh variable set DEPLOY_SERVICE_ACCOUNT --repo "$REPO" --body "$SA"
gh variable set WIF_PROVIDER --repo "$REPO" --body "$POOL/providers/claude-agent"
```

Push to `main` and watch the Actions tab. Permission changes can take a few
minutes to apply, so if the first sign-in fails, wait and re-run it.

- **Private cluster:** GitHub's runners must be able to reach the cluster's
  control plane. If they can't, use a self-hosted runner or set
  `use_dns_based_endpoint: true` on the "Connect to the cluster" step, if your
  cluster has a DNS endpoint that allows outside access.
- **`ImagePullBackOff`:** give the cluster's node service account the
  `roles/artifactregistry.reader` role on the `agents` repository.
- **Access:** `roles/container.developer` covers every cluster in the project
  and can read Kubernetes secrets. Protect `main`, because anyone who can push
  to it can deploy.
- **Undo a deploy:** `kubectl rollout undo deployment/claude-agent`

## Responses

| Code | Meaning |
|---|---|
| 200 | Answer returned |
| 400 | The request body is wrong |
| 401 | The token is missing or wrong |
| 429 | Both slots are busy, try again |
| 502 | The agent failed. Check `kubectl logs deployment/claude-agent` |
| 504 | It took longer than 120 seconds |

## Make it yours

- Replace `ORDERS` in `app.py` with your own database or API call.
- To add a tool, write another `@tool` function, then add it to both
  `create_sdk_mcp_server` and `allowed_tools`.
- Each question is independent. The agent doesn't remember earlier ones.
- For more traffic, raise `replicas` in `k8s.yaml`.

## Clean up

```bash
kubectl delete -f k8s.yaml
kubectl delete secret claude-agent-secrets
# Only if you created this cluster for the example:
gcloud container clusters delete agents --region "$REGION"
```
