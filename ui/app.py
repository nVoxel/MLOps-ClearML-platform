"""Streamlit UI for the sentiment model served by ClearML Serving."""

import os
import time

import pandas as pd
import requests
import streamlit as st

SERVING_BASE_URL = os.environ.get(
    "SERVING_BASE_URL", "http://clearml-serving-inference.clearml-serving:8080/serve"
).rstrip("/")
TIMEOUT_S = 15
ENDPOINTS = {
    "sentiment_live": "продакшен: маршрутизация между версиями (canary / blue-green)",
    "sentiment": "scikit-learn в контейнере инференса",
    "sentiment_triton": "ONNX на Triton Inference Server",
}
ENGINE_NAMES = {"sklearn": "scikit-learn", "triton": "Triton"}

EXAMPLES = {
    "— свой текст —": ("", ""),
    "Восторженный": (
        "Best purchase this year",
        "Works perfectly out of the box, battery lasts for days and the sound is amazing. "
        "Highly recommend!",
    ),
    "Разочарованный": (
        "Broke after a week",
        "Cheap plastic, stopped charging after seven days and support never answered. "
        "Waste of money.",
    ),
    "Смешанный": (
        "Good book, slow start",
        "The first hundred pages drag, but the ending is great and I couldn't put it down.",
    ),
    "С отрицанием": (
        "Not what I expected",
        "I wouldn't say it's bad, but it is not good either. Not worth the price.",
    ),
}


def predict(endpoint: str, reviews: list[dict]) -> tuple[dict, float]:
    body = {"reviews": reviews} if len(reviews) > 1 else reviews[0]
    started = time.perf_counter()
    response = requests.post(f"{SERVING_BASE_URL}/{endpoint}", json=body, timeout=TIMEOUT_S)
    elapsed_ms = (time.perf_counter() - started) * 1000
    response.raise_for_status()
    return response.json(), elapsed_ms


def show_error(exc: Exception) -> None:
    detail = ""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        detail = exc.response.text[:500]
    st.error(f"Сервис модели вернул ошибку: {exc}\n\n{detail}")


st.set_page_config(page_title="Тональность отзывов", page_icon="💬", layout="centered")
st.title("Анализ тональности отзывов")
st.caption(
    "Модель TF-IDF + логистическая регрессия, обученная на англоязычных отзывах "
    "Amazon и развёрнутая через ClearML Serving. Вводите текст на английском."
)

with st.sidebar:
    st.subheader("Эндпоинт")
    endpoint = st.radio(
        "Куда отправлять запросы",
        list(ENDPOINTS),
        format_func=lambda e: f"/{e}",
        captions=list(ENDPOINTS.values()),
    )
    st.code(f"{SERVING_BASE_URL}/{endpoint}", language=None)
    st.markdown(
        "Ответ содержит движок, id и версию модели, которая обработала запрос: "
        "при canary-маршрутизации видно, на какую версию попал каждый запрос."
    )

single, batch = st.tabs(["Один отзыв", "Пакет отзывов"])

with single:
    example = st.selectbox("Пример", list(EXAMPLES))
    default_title, default_text = EXAMPLES[example]
    title = st.text_input("Заголовок (необязательно)", value=default_title)
    text = st.text_area("Текст отзыва", value=default_text, height=150)

    if st.button("Определить тональность", type="primary", disabled=not text.strip()):
        try:
            result, elapsed_ms = predict(endpoint, [{"title": title, "text": text}])
        except requests.RequestException as exc:
            show_error(exc)
        else:
            pred = result["predictions"][0]
            p = pred["p_positive"]
            if pred["label"] == 1:
                st.success(f"Тональность: **{pred['label_name']}**")
            else:
                st.error(f"Тональность: **{pred['label_name']}**")
            st.progress(p, text=f"Вероятность позитивного отзыва: {p:.1%}")
            engine = ENGINE_NAMES.get(result.get("engine"), result.get("engine") or "—")
            cols = st.columns(4)
            cols[0].metric("Время ответа", f"{elapsed_ms:.0f} мс")
            cols[1].metric("Движок", engine)
            cols[2].metric("Версия модели", result.get("model_version") or "—")
            cols[3].metric("ID модели", (result.get("model_id") or "—")[:8])
            history = st.session_state.setdefault("history", [])
            history.insert(
                0,
                {
                    "отзыв": text[:80],
                    "тональность": pred["label_name"],
                    "P(позитивный)": p,
                    "эндпоинт": endpoint,
                    "движок": engine,
                    "модель": (result.get("model_id") or "")[:8],
                    "мс": round(elapsed_ms),
                },
            )

    if st.session_state.get("history"):
        st.subheader("История запросов")
        st.dataframe(pd.DataFrame(st.session_state["history"]), hide_index=True)

with batch:
    st.markdown("По одному отзыву в строке (до 64 строк).")
    lines = st.text_area("Отзывы", height=200, key="batch_text")
    reviews = [{"text": line} for line in lines.splitlines() if line.strip()][:64]
    if st.button("Оценить пакет", disabled=not reviews):
        try:
            result, elapsed_ms = predict(endpoint, reviews)
        except requests.RequestException as exc:
            show_error(exc)
        else:
            table = pd.DataFrame(
                {
                    "отзыв": [r["text"][:100] for r in reviews],
                    "тональность": [p["label_name"] for p in result["predictions"]],
                    "P(позитивный)": [p["p_positive"] for p in result["predictions"]],
                }
            )
            st.dataframe(table, hide_index=True)
            share = (table["тональность"] == "позитивный").mean()
            st.caption(f"{len(table)} отзывов за {elapsed_ms:.0f} мс, позитивных: {share:.0%}")
