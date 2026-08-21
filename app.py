"""
RAG Document Q&A — демо-приложение
Загружаешь документ (txt/pdf) → задаёшь вопрос на русском или английском →
бот отвечает, используя только содержимое документа, и показывает,
на основе какого фрагмента дан ответ.
"""

import io
import re

import chromadb
import streamlit as st
from anthropic import Anthropic
from pypdf import PdfReader

st.set_page_config(page_title="AI-помощник по документам", page_icon="📄", layout="centered")

# ---------- Вспомогательные функции ----------

def extract_text(uploaded_file) -> str:
    """Достаёт текст из .txt или .pdf файла."""
    if uploaded_file.name.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(uploaded_file.read()))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return uploaded_file.read().decode("utf-8", errors="ignore")


def chunk_text(text: str, max_chars: int = 500) -> list[str]:
    """Режет текст на смысловые куски по абзацам, не превышая max_chars."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks = []
    buffer = ""
    for p in paragraphs:
        if len(buffer) + len(p) < max_chars:
            buffer = f"{buffer}\n\n{p}".strip()
        else:
            if buffer:
                chunks.append(buffer)
            buffer = p
    if buffer:
        chunks.append(buffer)
    return chunks


@st.cache_resource(show_spinner=False)
def get_chroma_collection(name: str = "doc_collection"):
    client = chromadb.Client()
    # На повторный запуск в той же сессии коллекция может уже существовать —
    # пересоздаём с нуля, чтобы не путать документы разных загрузок.
    try:
        client.delete_collection(name)
    except Exception:
        pass
    return client.create_collection(name=name)


def build_index(chunks: list[str]):
    collection = get_chroma_collection()
    ids = [f"chunk_{i}" for i in range(len(chunks))]
    collection.add(documents=chunks, ids=ids)
    return collection


def answer_question(client: Anthropic, question: str, context_chunks: list[str]) -> str:
    context = "\n\n---\n\n".join(context_chunks)
    prompt = (
        "Ты — ассистент, который отвечает на вопросы СТРОГО на основе "
        "предоставленного текста. Если в тексте нет ответа, честно скажи, "
        "что не нашёл информации в документе.\n\n"
        f"Текст документа:\n{context}\n\n"
        f"Вопрос: {question}"
    )
    message = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text


# ---------- Интерфейс ----------

st.title("📄 AI-помощник по документам")
st.caption(
    "Загрузите документ (прайс, FAQ, договор, инструкцию) — бот будет отвечать "
    "клиентам, используя только его содержимое."
)

with st.sidebar:
    st.subheader("Настройка")
    api_key = st.text_input("Anthropic API key", type="password", help="Ключ не сохраняется, используется только в этой сессии")
    st.markdown("---")
    st.caption("Демо-версия проекта rag-document-qa")

uploaded_file = st.file_uploader("Загрузите документ", type=["txt", "pdf"])

if "chunks" not in st.session_state:
    st.session_state.chunks = None
if "messages" not in st.session_state:
    st.session_state.messages = []

if uploaded_file is not None:
    text = extract_text(uploaded_file)
    if not text.strip():
        st.error("Не удалось извлечь текст из файла.")
    else:
        chunks = chunk_text(text)
        st.session_state.chunks = chunks
        build_index(chunks)
        st.success(f"Документ загружен и разбит на {len(chunks)} фрагментов. Можно задавать вопросы.")

st.markdown("---")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("source"):
            with st.expander("Источник ответа"):
                st.markdown(msg["source"])

question = st.chat_input("Задайте вопрос по документу...")

if question:
    if not api_key:
        st.warning("Введите Anthropic API key в боковой панели.")
    elif st.session_state.chunks is None:
        st.warning("Сначала загрузите документ.")
    else:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        collection = get_chroma_collection()
        results = collection.query(query_texts=[question], n_results=3)
        top_chunks = results["documents"][0]

        client = Anthropic(api_key=api_key)
        with st.chat_message("assistant"):
            with st.spinner("Ищу ответ в документе..."):
                answer = answer_question(client, question, top_chunks)
            st.markdown(answer)
            source_text = "\n\n".join(f"> {c}" for c in top_chunks)
            with st.expander("Источник ответа"):
                st.markdown(source_text)

        st.session_state.messages.append(
            {"role": "assistant", "content": answer, "source": source_text}
        )
