# Claude agent on Google Kubernetes Engine

Small example agents built with the Claude Agent SDK, behind one HTTP API. Each
request can pick which example answers.

| Example | What it teaches |
|---|---|
| `running` (default) | Save data with a tool, and ask when details are missing |
| `orders` | Classify with fixed labels, definitions and tagged examples |

| File | What it does |
|---|---|
| `examples/<name>/prompt.txt` | An example's system prompt |
| `examples/<name>/tools.py` | An example's MCP tools |
| `examples/<name>/__init__.py` | An example's settings and test questions |
| `agent.py` | Runs any example |
| `app.py` | The API |
| `evaluate.py` | Tests the examples against the real Claude |
| `clock.py` | Today's date in the runner's time zone |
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
  -d '{"example": "running", "runner": "selva", "question": "I ran 3 miles today in 31:30"}'
```

To switch to another example, change the request:

```bash
curl -X POST http://localhost:8080/ask \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"example": "orders", "question": "Where is order A100?"}'
```

The first reply looks like this. The wording and numbers will vary:

```json
{"example": "running", "answer": "Saved! 3 miles in 31:30 is a 10:30 per mile pace.", "turns": 2, "cost_usd": 0.01}
```

`cost_usd` is the SDK's estimate, not your bill. If something fails, run
`docker logs claude-agent`. Stop it with `docker stop claude-agent`.

## 2. Prepare Google Cloud

This project uses the cluster `sjfitrunner` in `us-east4`. Do this once, in
[Cloud Shell](https://shell.cloud.google.com). Change only the project ID:

```bash
export PROJECT_ID="your-project-id"
export REGION="us-east4"
export CLUSTER="sjfitrunner"
gcloud config set project "$PROJECT_ID"

# Connect to the cluster
gcloud container clusters get-credentials "$CLUSTER" --location="$REGION"
kubectl get namespaces

# Create the image registry
gcloud services enable artifactregistry.googleapis.com
gcloud artifacts repositories create agents \
  --repository-format=docker --location="$REGION"

# Find the account the cluster's machines use, and let it read the images
NODE_SA="$(gcloud container clusters describe "$CLUSTER" --location="$REGION" \
  --format='value(autoscaling.autoprovisioningNodePoolDefaults.serviceAccount)')"
if [ -z "$NODE_SA" ] || [ "$NODE_SA" = "default" ]; then
  NODE_SA="$(gcloud projects describe "$PROJECT_ID" \
    --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
fi
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$NODE_SA" \
  --role="roles/container.defaultNodeServiceAccount" --condition=None
gcloud artifacts repositories add-iam-policy-binding agents \
  --location="$REGION" --member="serviceAccount:$NODE_SA" \
  --role="roles/artifactregistry.reader"
```

This assumes an Autopilot cluster.

## 3. Add the secrets to the cluster

Paste your Anthropic key when asked. It stays hidden:

```bash
read -rsp "Anthropic API key: " ANTHROPIC_API_KEY; echo
export API_TOKEN="$(openssl rand -hex 32)"

kubectl create secret generic claude-agent-secrets \
  --from-literal=ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  --from-literal=API_TOKEN="$API_TOKEN"
```

Now do step 5 to deploy. Step 4 works after the first deploy.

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
  -d '{"runner": "selva", "question": "What runs have I logged?"}'
```

Other apps in the same cluster and namespace can call `http://claude-agent/ask`.

To call it from the internet, add a GKE Gateway or Ingress with HTTPS first.
Don't just change the Service to `LoadBalancer`: that would send your token
unencrypted.

## 5. Deploy automatically with GitHub Actions

`.github/workflows/deploy.yml` builds, checks and deploys the agent on every
push to `main`. You don't need to push an image yourself. Do steps 2 and 3
first, because the workflow needs the registry and the secrets.

The files in this folder must sit at the top level of your GitHub repository.
GitHub signs in with Workload Identity Federation, so no Google key is stored.
Your Anthropic key stays in the cluster and never goes to GitHub.

**Connect GitHub to Google Cloud, once.** Use the same Cloud Shell tab, where
`PROJECT_ID` and `REGION` are set:

```bash
export REPO="selva-tech/sjfit-runner-agent"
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

**Tell GitHub where to deploy.** This uses the GitHub CLI. Run `gh auth login`
first if you haven't signed in. You can also add the same three variables under Settings > Secrets and variables > Actions > Variables:

```bash
gh variable set GCP_PROJECT_ID --repo "$REPO" --body "$PROJECT_ID"
gh variable set DEPLOY_SERVICE_ACCOUNT --repo "$REPO" --body "$SA"
gh variable set WIF_PROVIDER --repo "$REPO" --body "$POOL/providers/claude-agent"
```

Merge or push to `main` and watch the Actions tab. Permission changes can take a few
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

## Test the examples

Each example lists test questions and what the answer should contain. After you
change a prompt or a tool, build and test:

```bash
docker build -t claude-agent .
docker run --rm -e ANTHROPIC_API_KEY claude-agent python evaluate.py          # all
docker run --rm -e ANTHROPIC_API_KEY claude-agent python evaluate.py orders   # one
```

This calls the real Claude, so it uses a little API credit. It uses a temporary
run log, never your real one. The deploy workflow doesn't run it.

## Add an example

1. Copy a folder, such as `cp -R examples/orders examples/coach`. Use a name with
   only letters, numbers and `_`.
2. Write the prompt in `prompt.txt`. It is plain text, so quotes are fine.
   `{today}` becomes today's date.
3. Write the tools in `tools.py`, and return them from `build_tools`. Claude may
   use every tool in that list without asking.
4. Describe it and add test questions in `__init__.py`.
5. Run `python evaluate.py coach` as above, then call it with
   `"example": "coach"`.

## Good to know

- `runner` says whose log to use. Anyone with the API token can set it to any
  name, so add real sign-in before other people use this.
- Each message is independent. The agent remembers logged runs, not the chat.
- To change the default example, edit `EXAMPLE` in `k8s.yaml`.
- Keep `replicas` at 1. To run more copies, move the log to a shared database such
  as Cloud SQL first.
- Locally, the log is erased when the container stops. On Kubernetes it is kept on
  a disk.

## Clean up

This also deletes the disk, and every logged run with it:

```bash
kubectl delete -f k8s.yaml
kubectl delete secret claude-agent-secrets
# Only if nothing else uses this cluster:
gcloud container clusters delete sjfitrunner --location=us-east4
```
