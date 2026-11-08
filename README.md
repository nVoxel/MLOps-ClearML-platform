# MLOps ClearML platform

Course project for "MLOps для DevOps": a self-hosted MLOps platform built on
[ClearML](https://clear.ml) and Kubernetes, demonstrated on the Amazon Reviews
sentiment-analysis task.

## Target scope

| Points | Feature | Status |
|---|---|---|
| 4 | ClearML Server on Kubernetes, experiment tracking, dataset versions | in progress |
| 5 | ClearML Agent, data preparation pipeline | planned |
| 6 | Model training, metric/sample/model logging, remote runs on the agent | planned |
| 7 | ClearML Serving + Streamlit UI | planned |
| 8 | Triton Inference Server, canary / A-B deployment strategies | planned |
| 9 | Production monitoring, alerts, quality and performance metrics | planned |

## Environment

Single-node [k3s](https://k3s.io) cluster on an Ubuntu 24.04 VM
(8 vCPU, 22 GB RAM, 100 GB disk) on the home LAN.

| Service | URL |
|---|---|
| ClearML Web UI | http://192.168.1.15:30080 |
| ClearML API | http://192.168.1.15:30008 |
| ClearML Files | http://192.168.1.15:30081 |

## Repository layout

```
infra/
  helm/clearml/values.yaml       ClearML server Helm values (no secrets)
  scripts/gen-clearml-secrets.sh generates server keys and web login on the host
  scripts/deploy-clearml.sh      installs / upgrades the ClearML release
```

## Deploying ClearML Server

On the cluster host, with `kubectl` and `helm` configured:

```bash
./infra/scripts/deploy-clearml.sh
```

The script generates random server credentials into `~/.mlops-secrets`
(never committed), stores the apiserver overrides in a Kubernetes Secret and
installs the `clearml/clearml` chart into the `clearml` namespace.
The web login is in `~/.mlops-secrets/web-login.txt`.
