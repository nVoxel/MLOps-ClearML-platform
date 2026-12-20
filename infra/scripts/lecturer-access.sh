#!/usr/bin/env bash
# Print the reviewer's access sheet (Markdown, in Russian): every public
# address, the model endpoints and the logins. Contains passwords: redirect
# it into a private file, never into git, e.g. from a laptop
#   ssh <node> MLOps-ClearML-platform/infra/scripts/lecturer-access.sh \
#     > .mlops-secrets/lecturer-access.md
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"

field() { sed -n "s/^$1: //p" "$SECRETS_DIR/web-login.txt"; }
clearml_user="$(field user)"
clearml_password="$(field password)"
monitoring_user="—"
monitoring_password="—"
if [[ -f "$SECRETS_DIR/monitoring-login.env" ]]; then
  # shellcheck disable=SC1091
  . "$SECRETS_DIR/monitoring-login.env"
  monitoring_user="$MONITORING_USER"
  monitoring_password="$MONITORING_PASSWORD"
fi
alertmanager_row="не опубликован (только внутри кластера)"
[[ -n "$ALERTMANAGER_URL" ]] && alertmanager_row="$ALERTMANAGER_URL"
monitoring_login="без входа (только локальная сеть)"
[[ "$ACCESS_MODE" == ingress ]] && monitoring_login="логин для мониторинга, только чтение"

cat <<EOF
# Доступ к MLOps-платформе

Сформировано $(date '+%Y-%m-%d %H:%M %Z'), режим доступа: \`$ACCESS_MODE\`.

## Сервисы

| Что | Адрес | Вход |
|---|---|---|
| ClearML: эксперименты, датасеты, пайплайны, модели, отчёт | $WEB_URL | логин ClearML |
| Интерфейс Streamlit | $UI_URL | без входа |
| Grafana: дашборд «Анализ тональности: мониторинг в продакшене» | $GRAFANA_URL | без входа (просмотр) |
| Prometheus: цели, правила записи и алертов, алерты | $PROMETHEUS_URL | $monitoring_login |
| Alertmanager | $alertmanager_row | $monitoring_login |

## Учётные данные

| Для чего | Логин | Пароль |
|---|---|---|
| ClearML | \`$clearml_user\` | \`$clearml_password\` |
| Prometheus и Alertmanager (публичный HTTPS-доступ) | \`$monitoring_user\` | \`$monitoring_password\` |

## API модели

Базовый адрес: $SERVE_URL

| Эндпоинт | Что это |
|---|---|
| \`sentiment_live\` | продакшен: canary-маршрутизация между scikit-learn и Triton |
| \`sentiment\` | scikit-learn (TF-IDF + логистическая регрессия), движок custom |
| \`sentiment_triton\` | ONNX-модель на Triton Inference Server |
| \`sentiment_auto_live\` | auto-update: canary между двумя последними опубликованными версиями |

\`\`\`bash
curl -s -X POST $SERVE_URL/sentiment_live \\
  -H 'Content-Type: application/json' \\
  -d '{"title": "Great", "text": "Absolutely love it, works perfectly!"}'
\`\`\`
EOF
