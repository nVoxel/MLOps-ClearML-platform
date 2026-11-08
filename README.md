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
| 8 | Triton Inference Server, стратегии деплоя (canary / A-B) | запланировано |
| 9 | Мониторинг модели в продакшене, алерты, метрики качества и производительности | запланировано |

## Окружение

Одноузловой кластер [k3s](https://k3s.io) на виртуальной машине Ubuntu 24.04
(8 vCPU, 22 ГБ ОЗУ, диск 100 ГБ) в домашней сети.

| Сервис | Адрес |
|---|---|
| Веб-интерфейс ClearML | http://192.168.1.15:30080 |
| ClearML API | http://192.168.1.15:30008 |
| Файловый сервер ClearML | http://192.168.1.15:30081 |
| API модели (ClearML Serving) | http://192.168.1.15:30090/serve/sentiment |
| Интерфейс Streamlit | http://192.168.1.15:30501 |
| Prometheus | http://192.168.1.15:30909 |
| Grafana | http://192.168.1.15:30030 |

## Структура репозитория

```
infra/
  helm/clearml/values.yaml            values Helm-чарта ClearML Server (без секретов)
  helm/clearml-agent/values*.yaml     ClearML Agent (k8s glue), по релизу на очередь
  helm/clearml-serving/values.yaml    ClearML Serving: inference, statistics, Kafka, Prometheus, Grafana
  k8s/serving-nodeport.yaml           NodePort для API модели
  k8s/ui.yaml                         Deployment и Service интерфейса Streamlit
  images/clearml-k8s-glue/            образ glue: clearml-agent 3.x на Python 3.11
  scripts/gen-clearml-secrets.sh      генерирует ключи сервера и логин веб-интерфейса на хосте
  scripts/deploy-clearml.sh           устанавливает / обновляет ClearML Server
  scripts/build-image.sh              собирает образ buildah и загружает его в containerd k3s
  scripts/build-glue-image.sh         собирает образ glue
  scripts/deploy-clearml-serving.sh   создаёт сервис ClearML Serving и разворачивает чарт
  scripts/deploy-ui.sh                собирает и разворачивает интерфейс Streamlit
  scripts/deploy-clearml-agent.sh     создаёт очереди, устанавливает / обновляет агентов
  scripts/rotate-agent-credentials.sh перевыпускает API-ключ агента
sentiment/
  config.py                           имена проекта, датасетов, очередей и источника данных
  text.py                             очистка текста отзывов (только stdlib, переиспользуется в serving)
  data/upload_raw.py                  загрузка сырых данных как версий датасета ClearML
  data/io.py                          чтение версий датасета в pandas
  pipelines/data_prep.py              пайплайн подготовки данных
  train.py                            обучение TF-IDF модели с трекингом (локально или --remote)
  experiments/sweep.py                перебор гиперпараметров на агентах
  experiments/report.py               отчёт «Сравнение моделей» в ClearML Reports
  serving/deploy_model.py             публикует лучшую модель и регистрирует её в ClearML Serving
serving/sentiment_endpoint/           код эндпоинта (pre/postprocess, движок custom)
ui/                                   интерфейс Streamlit (app.py, Dockerfile)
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
`clearml-serving`: сервис инференса (FastAPI), сервис статистики (Kafka ->
Prometheus), Kafka, Prometheus и Grafana. Triton включается на следующем шаге.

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
(до 64 отзывов).

## Интерфейс Streamlit

[`ui/app.py`](ui/app.py) — веб-интерфейс к API модели
(http://192.168.1.15:30501): один отзыв с примерами (результат, вероятность,
время ответа, id и версия модели, история запросов) и пакетная оценка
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
