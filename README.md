# MLOps-платформа на ClearML

Итоговый проект курса «MLOps для DevOps»: самостоятельно развёрнутая
MLOps-платформа на базе [ClearML](https://clear.ml) и Kubernetes на примере
задачи анализа тональности отзывов Amazon (Amazon Reviews).

## Объём работ

| Баллы | Что сделано | Статус |
|---|---|---|
| 4 | ClearML Server в Kubernetes, трекинг экспериментов, версии датасета | готово |
| 5 | ClearML Agent, пайплайн подготовки данных | готово |
| 6 | Обучение модели, логирование метрик, примеров и моделей, удалённый запуск на агенте | готово |
| 7 | ClearML Serving и интерфейс на Streamlit | готово |
| 8 | Triton Inference Server, стратегии деплоя (canary, A/B, blue-green, auto-update) | готово |
| 9 | Мониторинг модели в продакшене, алерты, метрики качества и производительности | готово |

## Окружение

Одноузловой кластер [k3s](https://k3s.io) на виртуальной машине Ubuntu 24.04
(8 vCPU, 22 ГБ ОЗУ, диск 100 ГБ) в домашней сети.

Адреса сервисов зависят от режима доступа узла
([`infra/scripts/lib/platform.sh`](infra/scripts/lib/platform.sh)): дома —
NodePort в локальной сети (таблица ниже), на публичной машине — HTTPS по
отдельному имени на каждый сервис (раздел
[«Развёртывание в Yandex Cloud»](#развёртывание-в-yandex-cloud)).

Публичная копия для проверки (Yandex Cloud, логины передаются отдельно):

| Сервис | Адрес |
|---|---|
| Веб-интерфейс ClearML | https://app.153-51-181-240.sslip.io |
| API модели, продакшен | https://serve.153-51-181-240.sslip.io/serve/sentiment_live |
| Интерфейс Streamlit | https://ui.153-51-181-240.sslip.io |
| Grafana (просмотр без логина) | https://grafana.153-51-181-240.sslip.io |
| Prometheus / Alertmanager (только чтение) | https://prometheus.153-51-181-240.sslip.io, https://alertmanager.153-51-181-240.sslip.io |

Домашняя ВМ:

| Сервис | Адрес |
|---|---|
| Веб-интерфейс ClearML | http://192.168.1.15:30080 |
| ClearML API | http://192.168.1.15:30008 |
| Файловый сервер ClearML | http://192.168.1.15:30081 |
| API модели, продакшен (маршрутизация) | http://192.168.1.15:30090/serve/sentiment_live |
| API модели: scikit-learn / Triton | http://192.168.1.15:30090/serve/sentiment, `/sentiment_triton` |
| Интерфейс Streamlit | http://192.168.1.15:30501 |
| Prometheus (метрики, правила алертов) | http://192.168.1.15:30909 |
| Grafana (дашборд «Анализ тональности: мониторинг в продакшене», просмотр без логина) | http://192.168.1.15:30030 |

## Структура репозитория

```
infra/
  helm/clearml/values.yaml            values Helm-чарта ClearML Server (без секретов)
  helm/clearml-agent/values*.yaml     ClearML Agent (k8s glue), по релизу на очередь
  helm/clearml-serving/values.yaml    ClearML Serving: inference, statistics, Kafka, Prometheus, Grafana
  k8s/serving-nodeport.yaml           NodePort для API модели
  k8s/ui.yaml                         Deployment и Service интерфейса Streamlit
  k8s/monitoring.yaml                 проба качества (CronJob), генератор нагрузки, Services метрик
  k8s/ingress.yaml                    публичные HTTPS-маршруты Traefik, вход и режим «только чтение» для мониторинга
  k8s/traefik-config.yaml             Traefik: сертификаты Let's Encrypt, редирект HTTP -> HTTPS
  cloud/create-vm.sh                  создаёт ВМ в Yandex Cloud: группа безопасности, статический IP
  cloud/migrate-state.sh              разовый перенос секретов и данных ClearML на другой узел
  cloud/delete-vm.sh                  останавливает или удаляет облачную ВМ
  helm/clearml-serving/values-monitoring.yaml  scrape-джобы, правила записи и алертов, Alertmanager, Grafana
  helm/clearml-serving/values-telegram.template.yaml  получатель алертов Telegram
  monitoring/grafana/                 дашборд Grafana (JSON)
  images/sentiment-monitor/           образ проб мониторинга
  images/clearml-k8s-glue/            образ glue: clearml-agent 3.x на Python 3.11
  scripts/gen-clearml-secrets.sh      генерирует ключи сервера и логин веб-интерфейса на хосте
  scripts/deploy-clearml.sh           устанавливает / обновляет ClearML Server
  scripts/build-image.sh              собирает образ buildah и загружает его в containerd k3s
  scripts/build-glue-image.sh         собирает образ glue
  scripts/deploy-clearml-serving.sh   создаёт сервис ClearML Serving и разворачивает чарт
  scripts/deploy-ui.sh                собирает и разворачивает интерфейс Streamlit
  scripts/deploy-monitoring.sh        разворачивает пробы мониторинга и включает статистику эндпоинтов
  scripts/deploy-clearml-agent.sh     создаёт очереди, устанавливает / обновляет агентов
  scripts/rotate-agent-credentials.sh перевыпускает API-ключ агента
  scripts/setup-telegram-egress.sh    туннель AmneziaWG только для подсетей Telegram
  scripts/lib/platform.sh             адреса платформы: NodePort (дом) или HTTPS-имена (облако)
  scripts/bootstrap-node.sh           готовит чистый Ubuntu-узел: k3s, Helm, uv с проверкой контрольных сумм
  scripts/deploy-ingress.sh           публикует сервисы через Traefik (режим ingress)
  scripts/rewrite-addresses.sh        после переноса меняет сохранённые в ClearML адреса на новые
  scripts/verify_artifacts.py         скачивает каждую модель и артефакт по публичному адресу
  scripts/lecturer-access.sh          лист доступа для проверяющего (адреса и логины, в git не попадает)
sentiment/
  config.py                           имена проекта, датасетов, очередей и источника данных
  text.py                             очистка текста отзывов (только stdlib, переиспользуется в serving)
  data/upload_raw.py                  загрузка сырых данных как версий датасета ClearML
  data/io.py                          чтение версий датасета в pandas
  pipelines/data_prep.py              пайплайн подготовки данных
  train.py                            обучение TF-IDF модели с трекингом (локально или --remote)
  experiments/sweep.py                перебор гиперпараметров на агентах
  experiments/report.py               отчёт «Сравнение моделей» в ClearML Reports
  serving/deploy_model.py             публикует модель и регистрирует её в ClearML Serving (custom / triton)
  serving/export_onnx.py              экспорт классификатора в ONNX для Triton со сверкой
  serving/strategy.py                 стратегии деплоя: canary, A/B, blue-green, auto-update, проверка трафика
  monitoring/setup_metrics.py         включает статистику запросов ClearML Serving по эндпоинтам
  monitoring/probe.py                 проба качества и генератор нагрузки (с имитацией дрейфа)
serving/sentiment_endpoint/           код эндпоинта scikit-learn (движок custom)
serving/sentiment_triton/             код эндпоинта Triton (TF-IDF в preprocess, ONNX в Triton)
ui/                                   интерфейс Streamlit (app.py, Dockerfile)
docs/images/                          скриншоты (уведомления в Telegram)
requirements.txt                      точные версии зависимостей из uv.lock для задач агента
```

## Python-окружение

Python 3.11, зависимости через [uv](https://docs.astral.sh/uv/). Версии
`scikit-learn` и `numpy` закреплены такими же, как в образе инференса
`clearml-serving`, чтобы сериализованные модели загружались там без изменений.

```bash
uv sync
uv run clearml-init   # вставить ключи из Settings -> Workspace веб-интерфейса
```

## Данные

Источник: [`fancyzhx/amazon_polarity`](https://huggingface.co/datasets/fancyzhx/amazon_polarity)
(Apache-2.0), зафиксирован на конкретном коммите. Метки: `0` — негативный
отзыв, `1` — позитивный.

```bash
uv run python sentiment/data/upload_raw.py
```

| Датасет | Версия | Содержимое |
|---|---|---|
| `amazon-reviews-raw` | 1.0 | батч 0 (40 тыс. отзывов) |
| `amazon-reviews-raw` | 1.1 | 1.0 + батч 1 (80 тыс.) |
| `amazon-reviews-raw` | 1.2 | 1.1 + батч 2 (120 тыс.) |
| `amazon-reviews-holdout` | 1.0 | 20 тыс. отзывов из тестовой части источника |

Каждая версия — дочерняя по отношению к предыдущей и хранит только новый
батч. К каждой версии приложены превью таблицы и гистограммы распределения
меток и длины отзывов. Отложенная выборка (holdout) общая для всех
экспериментов, поэтому их метрики сравнимы.

## Пайплайн подготовки данных

[`sentiment/pipelines/data_prep.py`](sentiment/pipelines/data_prep.py)
превращает версию сырого датасета в версию `amazon-reviews-prepared`:

| Шаг | Что делает |
|---|---|
| `clean` | проверяет колонки и метки, собирает вход модели (очищенные заголовок и текст, см. `sentiment/text.py`), удаляет дубликаты и отзывы короче `min_words` слов |
| `split` | стратифицированное разбиение на train / validation (`val_size`, `seed`) |
| `publish` | сохраняет `train.parquet` и `val.parquet` как новую версию подготовленного датасета с тем же номером, что у сырой; в метаданных — число строк и id исходного сырого датасета |

```bash
uv run python sentiment/pipelines/data_prep.py                    # на агентах
uv run python sentiment/pipelines/data_prep.py --raw-version 1.1  # конкретная сырая версия
uv run python sentiment/pipelines/data_prep.py --local            # всё в текущем процессе
```

При удалённом запуске контроллер пайплайна ставится в очередь `services` и
запускает каждый шаг в очереди `default`. Шаги клонируются из GitHub на
текущем коммите, поэтому перед запуском нужно сделать push. Пайплайн можно
перезапустить из веб-интерфейса с другими параметрами
(Pipelines -> «подготовка данных» -> New run).

## Эксперименты

[`sentiment/train.py`](sentiment/train.py) обучает TF-IDF классификатор на
версии подготовленного датасета: `logreg` (логистическая регрессия), `sgd`
(линейная модель, обучаемая по эпохам) или `nb` (complement naive Bayes).

```bash
uv run python sentiment/train.py --model logreg                 # локально
uv run python sentiment/train.py --model sgd --remote           # на агенте
uv run python sentiment/train.py --dataset_version 1.0 --max_features 20000
```

В каждом запуске сохраняются:

- параметры (раздел `Args`, редактируется при клонировании задачи) и
  использованные версии датасетов (алиасы `train`, `holdout`);
- для `sgd` — кривые loss и accuracy на train и validation по эпохам;
- accuracy, F1, precision, recall, ROC AUC и log loss на validation и holdout;
- отчёт классификации, матрица ошибок и ROC-кривая на holdout;
- наиболее информативные слова для каждого класса;
- примеры предсказаний и самые уверенные ошибки;
- обученный пайплайн scikit-learn как модель ClearML (метки, теги, метаданные).

Удалённый запуск ставит в под задачи ровно `requirements.txt` (экспорт из
`uv.lock`) и использует тот коммит, на котором задача была создана. Любой
завершённый запуск можно повторить с другими настройками из веб-интерфейса:
правый клик -> Clone, изменить `Args`, Enqueue в `default`.

### Перебор гиперпараметров

```bash
uv run python sentiment/experiments/sweep.py --remote
```

Клонирует последнюю задачу обучения для каждой комбинации модели
(`logreg`, `sgd`, `nb`) x `max_features` (20 тыс., 100 тыс.) x `ngram_max`
(1, 2), запускает 12 клонов в `default` по два одновременно и ранжирует их по
F1 на validation. Сам оптимизатор работает в очереди `services`.

### Отчёт со сравнением моделей

```bash
uv run python sentiment/experiments/report.py
```

Создаёт (или обновляет) отчёт **«Сравнение моделей»** в разделе Reports
веб-интерфейса: лучшая конфигурация, лучший запуск для каждого типа модели и
таблица всех запусков с метриками на validation и holdout и ссылками на
эксперименты.

## Деплой модели: ClearML Serving

ClearML Serving развёрнут Helm-чартом `clearml/clearml-serving` в namespace
`clearml-serving`: сервис инференса (FastAPI), Triton Inference Server,
сервис статистики (Kafka -> Prometheus), Kafka, Prometheus и Grafana.

```bash
./infra/scripts/deploy-clearml-serving.sh       # на хосте кластера
uv run python sentiment/serving/deploy_model.py # публикация и регистрация модели
```

`deploy_model.py` выбирает завершённый запуск обучения с лучшим F1 на
validation (так же, как отчёт), публикует его модель и добавляет её на
эндпоинт `sentiment` с движком `custom`. Код эндпоинта
([`serving/sentiment_endpoint`](serving/sentiment_endpoint/__init__.py))
загружается вместе с копией `sentiment/text.py`, поэтому запросы очищаются
ровно так же, как обучающие данные:

- `preprocess` — проверка запроса и очистка текста;
- `process` — `predict_proba` пайплайна scikit-learn;
- `postprocess` — метка, название класса и вероятность позитивного отзыва,
  плюс id и версия модели, обработавшей запрос.

Пример запроса:

```bash
curl -s -X POST http://192.168.1.15:30090/serve/sentiment \
  -H 'Content-Type: application/json' \
  -d '{"title": "Great", "text": "Absolutely love it, works perfectly!"}'
# {"predictions":[{"label":1,"label_name":"позитивный","p_positive":1.0}],
#  "model_id":"baa17f1f...","model_version":""}
```

Пакетный запрос: `{"reviews": [{"text": "..."}, {"text": "...", "title": "..."}]}`
(до 64 отзывов). Если код эндпоинта поменялся, а модель — нет, ClearML
Serving не перечитывает его сам: нужно перезапустить
`deployment/clearml-serving-inference`.

## Triton Inference Server

Сервис инференса ClearML Serving передаёт в Triton только числовые тензоры,
поэтому модель разделена на две части:

- **TF-IDF** считается в `preprocess` эндпоинта
  ([`serving/sentiment_triton`](serving/sentiment_triton/__init__.py)):
  векторизатор берётся из той модели scikit-learn, из которой экспортирован
  ONNX (метаданные `source_model_id`), и кэшируется по id модели;
- **линейный классификатор** выполняется в Triton как ONNX-граф
  `p_positive = sigmoid(features @ W + b)` — это ровно `predict_proba[:, 1]`
  логистической регрессии (и SGD / naive Bayes с соответствующими весами).

```bash
uv run python sentiment/serving/export_onnx.py --task-id <id запуска обучения>
uv run python sentiment/serving/deploy_model.py --engine triton
```

`export_onnx.py` — отдельная задача ClearML («экспорт модели в ONNX»): строит
граф (IR 8, opset 13 — под onnxruntime 1.12 в образе Triton), сверяет его с
scikit-learn на holdout через onnxruntime (максимальное расхождение
вероятности 2.5e-07, метки совпадают на 100 %) и регистрирует модель ONNX
папкой с `model.onnx` (одиночный файл clearml-serving переименовал бы в
`model.bin`, который бэкенд ONNX не ищет). Конфигурация Triton: платформа
`onnxruntime_onnx`, `max_batch_size=64`, динамический батчинг с задержкой
до 2 мс.

Наблюдение: на этой модели Triton медленнее (p50 ~ 72 мс против ~2 мс у
scikit-learn), потому что плотный вектор TF-IDF из 100 тыс. признаков
передаётся по gRPC. Triton выигрывает на тяжёлых моделях и GPU; здесь он
показывает интеграцию и стратегии переключения между движками.

## Стратегии деплоя

Продакшен-адрес — `/serve/sentiment_live`: canary-эндпоинт ClearML Serving,
который распределяет запросы между двумя постоянно работающими эндпоинтами
по весам. Стратегии меняют только веса, адрес для клиентов не меняется.

| Эндпоинт | Что это |
|---|---|
| `sentiment` | стабильная версия: scikit-learn, логистическая регрессия на 50 тыс. признаков |
| `sentiment_triton` | кандидат: ONNX-модель на Triton, логистическая регрессия на 100 тыс. признаков |
| `sentiment_live` | маршрутизация между ними (canary / A/B / blue-green) |
| `sentiment_auto/<версия>` | auto-update: две последние *опубликованные* версии модели `tfidf-logreg` |
| `sentiment_auto_live` | canary между ними: новейшая версия получает 10 % трафика |

```bash
uv run python sentiment/serving/strategy.py canary --weight 0.1  # 90 / 10
uv run python sentiment/serving/strategy.py ab                   # 50 / 50
uv run python sentiment/serving/strategy.py promote              # blue-green: 0 / 100
uv run python sentiment/serving/strategy.py rollback             # откат: 100 / 0
uv run python sentiment/serving/strategy.py auto --weight 0.1    # auto-update + canary
uv run python sentiment/serving/strategy.py traffic -n 300       # проверка распределения
```

`traffic` отправляет N запросов и сохраняет в ClearML задачу
«проверка маршрутизации» с таблицей и графиком: какой движок и какая модель
ответили и с какой задержкой. Результаты проверок:

| Стратегия | Ожидалось | Получено |
|---|---|---|
| canary 80 / 20 | 20 % на Triton | 15 % из 200 запросов |
| blue-green `promote` | 100 % на Triton | 100 / 100 |
| `rollback` | 100 % на scikit-learn | 100 / 100 |
| canary 90 / 10 | 10 % на Triton | 11,3 % из 300 запросов |
| auto-update canary | 10 % на новую версию | 10 % из 200 запросов |

Auto-update: при публикации новой модели с именем `tfidf-logreg` в проекте
она автоматически появляется как следующая версия `sentiment_auto`, а
`sentiment_auto_live` сразу даёт ей 10 % трафика (rolling-обновление без
ручной регистрации). Схема маршрутизации видна на графике задачи сервиса
«Amazon Reviews serving» (проект DevOps) в веб-интерфейсе ClearML.

## Мониторинг в продакшене

```bash
./infra/scripts/deploy-clearml-serving.sh   # Prometheus, Alertmanager, Pushgateway, Grafana
./infra/scripts/deploy-monitoring.sh        # пробы, генератор нагрузки, статистика эндпоинтов
```

Откуда берутся метрики:

| Источник | Что измеряет |
|---|---|
| сервис статистики ClearML Serving (Kafka -> Prometheus) | по каждому эндпоинту: число запросов, задержка на сервере, и значения, которые отдаёт код эндпоинта: `p_positive`, доля позитивных предсказаний, длина отзыва в словах |
| Triton (`:8002/metrics`) | инференсы, ошибки, время в очереди и вычислений, размер динамического батча |
| генератор нагрузки `sentiment-load` | постоянный трафик 2 запроса/с на `sentiment_live`, метрики с точки зрения клиента: статус, движок и модель ответа, задержка |
| проба качества `sentiment-quality-probe` (CronJob, раз в 10 минут) | 320 размеченных отзывов из holdout через `sentiment_live`; accuracy и F1 по каждой ответившей модели -> Pushgateway |

Метки на реальном трафике неизвестны, поэтому качество в продакшене меряется
пробой на размеченной контрольной выборке, а без меток — по косвенным
признакам дрейфа: доле позитивных предсказаний (на обучении 0.503) и доле
очень коротких отзывов, не длиннее 25 слов (на обучении 6 %).

Имена метрик сервиса статистики имеют вид `<эндпоинт>:<переменная>`;
при сборе Prometheus переписывает их в `serving_<переменная>{endpoint="..."}`,
чтобы один запрос охватывал все эндпоинты, включая новые версии auto-update.
Гистограммы ClearML Serving не накопительные (каждая корзина считает только
свои наблюдения, а `_sum` хранит число наблюдений), поэтому правила записи
сначала собирают накопительные корзины для `histogram_quantile`, а средние
считают по корзинам. Проба качества шлёт по одному отзыву на запрос, чтобы
серверная задержка была сравнима с живым трафиком.

Правила алертов (Prometheus -> Alertmanager, тексты на русском):

| Алерт | Условие | Уровень |
|---|---|---|
| `SentimentHighLatency` | p95 задержки эндпоинта > 250 мс 5 минут | warning |
| `SentimentErrors` | доля неуспешных запросов > 5 % 3 минуты | critical |
| `SentimentNoTraffic` | нет запросов 10 минут | warning |
| `SentimentPredictionDrift` | доля позитивных предсказаний за 15 минут отличается от 0.50 больше чем на 0.15 | warning |
| `SentimentInputDrift` | доля отзывов не длиннее 25 слов за 15 минут > 30 % (на обучении 6 %) | warning |
| `SentimentQualityDrop` | accuracy на контрольной выборке < 0.88 два запуска пробы подряд (15 минут) | critical |
| `SentimentQualityProbeStale` | проба качества не проходила 30 минут | warning |
| `TritonInferenceFailures` | ошибки инференса в Triton | warning |
| `MonitoringTargetDown` | недоступен источник метрик | critical |

Уведомления: Alertmanager отправляет алерты и их разрешение в Telegram
(шаблон `telegram.ru` в `values-monitoring.yaml`). Токен бота и id чата
лежат в `~/.mlops-secrets/telegram.env` (`TELEGRAM_BOT_TOKEN`,
`TELEGRAM_CHAT_ID`); токен монтируется в Alertmanager из Secret и в values
не попадает.

Уведомления из облачной копии: алерты при перезапуске сервисов
(`MonitoringTargetDown`, `SentimentNoTraffic`), их автоматическое
разрешение и тестовый алерт `NotificationTestCloud`.

<img src="docs/images/telegram-alerts.webp" alt="Алерты и их разрешение в Telegram" width="480">

Если провайдер блокирует Telegram, трафик до него идёт через туннель
AmneziaWG:

```bash
./infra/scripts/setup-telegram-egress.sh
```

Скрипт берёт клиентский конфиг из `~/.mlops-secrets/amneziawg.conf` (в git
не попадает), ставит AmneziaWG и поднимает интерфейс `awg0`
(`awg-quick@awg0`, переживает перезагрузку). В туннель уходят только
опубликованные подсети Telegram (`AllowedIPs` заменяется на них), остальной
трафик узла и кластера — LAN, образы, GitHub, ClearML — идёт обычным
маршрутом; DNS из конфига не применяется. Поды выходят в Telegram через
таблицу маршрутизации узла (flannel делает masquerade), для пересылаемого
трафика включено ограничение TCP MSS. Вместо туннеля можно задать
HTTP/SOCKS5-прокси: `TELEGRAM_PROXY_URL` в `telegram.env`.

Дашборд Grafana «Анализ тональности: мониторинг в продакшене» (папка
«Тональность отзывов», он же домашний): трафик и задержки по эндпоинтам,
распределение трафика по движкам (видны canary / blue-green), доля ошибок,
accuracy и F1 пробы качества по эндпоинтам и моделям, дрейф предсказаний и
входных данных,
гистограмма `P(позитивный)`, метрики Triton и список активных алертов.

Имитация дрейфа для проверки алертов:

```bash
kubectl -n clearml-serving set env deployment/sentiment-load DRIFT=negative  # только негативные отзывы
kubectl -n clearml-serving set env deployment/sentiment-load DRIFT=short     # только заголовки
kubectl -n clearml-serving set env deployment/sentiment-load DRIFT=none      # обычный трафик
```

## Интерфейс Streamlit

[`ui/app.py`](ui/app.py) — веб-интерфейс к API модели
(http://192.168.1.15:30501): выбор эндпоинта (`sentiment_live`, `sentiment`,
`sentiment_triton`), один отзыв с примерами (результат, вероятность, время
ответа, движок, id и версия модели, история запросов) и пакетная оценка
отзывов. Образ собирается на узле через buildah и разворачивается в тот же
namespace; интерфейс обращается к сервису инференса по внутреннему адресу
кластера.

```bash
./infra/scripts/deploy-ui.sh
```

## Развёртывание платформы

На хосте кластера, где настроены `kubectl` и `helm`:

```bash
./infra/scripts/deploy-clearml.sh
```

Скрипт генерирует случайные ключи сервера в `~/.mlops-secrets` (в git не
попадают), кладёт переопределения конфигурации apiserver в Kubernetes Secret
и устанавливает чарт `clearml/clearml` в namespace `clearml`. Логин и пароль
веб-интерфейса — в `~/.mlops-secrets/web-login.txt`.

Две правки поверх чарта, обе найдены проверкой развёрнутого сервера:

- файловый сервер входил в apiserver встроенными в образ (публично
  известными) ключами системной учётной записи `fileserver`, и apiserver их
  принимал, а сгенерированные чартом ключи файлового сервера нигде не
  использовались. Теперь `deploy-clearml.sh` регистрирует в apiserver наши
  ключи (`secure.conf`, там же свой секрет сессий), файловый сервер получает
  те же ключи через переменные окружения, а встроенные ключи всех системных
  учёток получают 401;
- файловый сервер отдаёт файлы только с токеном ClearML, но искал его в
  cookie со стандартным именем, а чарт переименовывает cookie сессии. Без
  правки скачивание артефактов из веб-интерфейса получало 401; в
  `values.yaml` файловому серверу разрешены оба имени.

Адреса, которые видят клиенты и поды (API, файлы, веб, serving), задаёт
`~/.mlops-platform.env` на узле (`ACCESS_MODE`, `NODE_IP`, `DOMAIN`), по
умолчанию — NodePort домашней ВМ; все скрипты `deploy-*.sh` берут их из
[`infra/scripts/lib/platform.sh`](infra/scripts/lib/platform.sh).

```bash
./infra/scripts/build-glue-image.sh
./infra/scripts/deploy-clearml-agent.sh
```

Официальный образ glue (`allegroai/clearml-agent-k8s-base`) работает на
Python 3.6 и поддерживает только `clearml-agent` 1.9.3, который не умеет
перекладывать задачи в очередь на ClearML Server 2.x. `build-glue-image.sh`
собирает замену через buildah (`clearml-agent` 3.0.3, `kubectl` и
соответствующий launcher, всё с проверкой контрольных сумм) и импортирует
образ в containerd k3s, поэтому registry не нужен.

`deploy-clearml-agent.sh` разворачивает ClearML Agent в режиме Kubernetes
glue: по небольшому glue-поду на очередь (`default`, `services`), который
запускает отдельный под для каждой задачи. Поды задач используют
`python:3.11-bookworm` и общие кэши pip и ClearML на узле. Токен GitHub с
правами только на чтение в `~/.mlops-secrets/github.env` (`GIT_USER`,
`GIT_PASS`) позволяет им клонировать этот приватный репозиторий.

## Развёртывание в Yandex Cloud

Публичная копия платформы для проверки: ВМ 4 vCPU (Intel Ice Lake, 100 %),
16 ГБ ОЗУ, сетевой SSD 64 ГБ, статический IP. Порядок (с ноутбука, где
настроен `yc`; `SSH_OPTS="-i ~/.ssh/mlops_vm"`, `CLOUD=voxel@<IP>`):

```bash
./infra/cloud/create-vm.sh                                 # группа безопасности, IP, ВМ
rsync -a --exclude /data --exclude /.venv --exclude /.git --exclude /.mlops-secrets \
  ./ $CLOUD:MLOps-ClearML-platform/
ssh $CLOUD MLOps-ClearML-platform/infra/scripts/bootstrap-node.sh
./infra/cloud/migrate-state.sh secrets mlops-vm $CLOUD     # те же ключи и id компании
ssh $CLOUD MLOps-ClearML-platform/infra/scripts/deploy-clearml.sh
./infra/cloud/migrate-state.sh data mlops-vm $CLOUD        # MongoDB, Elasticsearch, файлы
ssh $CLOUD MLOps-ClearML-platform/infra/scripts/rewrite-addresses.sh
# дальше на узле: build-glue-image.sh, deploy-clearml-agent.sh,
# deploy-clearml-serving.sh, deploy-ui.sh, deploy-monitoring.sh, deploy-ingress.sh
```

`create-vm.sh` пишет на ВМ `~/.mlops-platform.env` с `ACCESS_MODE=ingress`,
поэтому все адреса становятся `https://<сервис>.<IP через дефисы>.sslip.io`
(sslip.io — бесплатный DNS, где имя указывает на IP из самого имени):

| Имя | Сервис | Доступ |
|---|---|---|
| `app.` / `api.` / `files.` | веб-интерфейс, API и файлы ClearML | логин ClearML |
| `ui.` | Streamlit | без входа |
| `serve.` | API модели, `/serve/<эндпоинт>` | без входа, ограничение 20 запросов/с с адреса |
| `grafana.` | дашборды | просмотр без входа |
| `prometheus.` | цели, правила, алерты | отдельный логин, только чтение |
| `alertmanager.` | алерты и маршрутизация | отдельный логин, только чтение |

Безопасность публичной машины:

- группа безопасности открывает только 80 и 443 для всех и 22 для адреса
  администратора; NodePort-сервисы, API Kubernetes, kubelet и сеть подов
  снаружи недоступны;
- TLS-сертификаты Let's Encrypt получает Traefik, HTTP перенаправляется на
  HTTPS;
- Prometheus и Alertmanager за логином (`~/.mlops-secrets/monitoring-login.env`)
  и только на чтение: маршрут пропускает GET/HEAD (у Prometheus ещё POST к
  эндпоинтам запросов), поэтому `/-/quit`, `/-/reload`, admin API, новые
  silence и отправка алертов снаружи получают 404;
- поды и сам узел обращаются к публичным именам через внутренний адрес
  Traefik (CoreDNS и `/etc/hosts`), поэтому ссылки на файлы, которые ClearML
  сохраняет с публичным адресом, работают и изнутри кластера.

Перенос данных — разовое копирование томов через SSH (ClearML на время
копирования остановлен на обеих машинах, затем запускается снова), после
него `rewrite-addresses.sh` меняет адреса домашней ВМ в MongoDB (ссылки на
модели и артефакты, адрес выгрузки задач, текст отчёта) и в событиях
Elasticsearch (таблицы со ссылками, логи). `verify_artifacts.py` затем
скачивает каждую модель и артефакт по публичному адресу файлового сервера.

Лист доступа для проверяющего (адреса, эндпоинты, логины) печатает
`lecturer-access.sh`; его вывод хранится вне git. Остановить или удалить
облачную машину — `./infra/cloud/delete-vm.sh [--stop]`.
