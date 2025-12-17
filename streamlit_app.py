import io
import re
import streamlit as st
from PIL import Image
from openai import OpenAI

# Optional imports for PDF and OCR; if not available, we'll handle gracefully.
try:
    import pytesseract
except Exception:
    pytesseract = None
try:
    from PyPDF2 import PdfReader
except Exception:
    PdfReader = None


def extract_text_from_pdf(uploaded_file) -> str:
    if PdfReader is None:
        return ""
    try:
        # PdfReader can accept a file-like object
        reader = PdfReader(uploaded_file)
        texts = []
        for page in reader.pages:
            try:
                texts.append(page.extract_text() or "")
            except Exception:
                continue
        return "\n".join(texts)
    except Exception:
        return ""


def ocr_image(uploaded_file) -> str:
    if pytesseract is None:
        return ""
    try:
        image = Image.open(uploaded_file)
        text = pytesseract.image_to_string(image, lang='kor+eng')
        return text
    except Exception:
        return ""


def split_into_sentences(text: str):
    # Very simple sentence splitter supporting Korean punctuation and newlines
    if not text:
        return []
    text = text.replace('\r', '\n')
    parts = []
    # split by newline first
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        # split by sentence end punctuation
        sentence_parts = re.split(r'(?<=[.!?。！？])\s+', line)
        for s in sentence_parts:
            s = s.strip()
            if s:
                parts.append(s)
    return parts


st.set_page_config(page_title="Process-Writing with AI ✨")
st.title("Process-Writing with AI ✨")

st.write("문장 단위 문법 첨삭 및 한글 단어 영문 번역 기능을 제공합니다.")

if "messages" not in st.session_state:
    st.session_state.messages = []

# Read API key from Streamlit secrets; the user already stored it in .streamlit/secrets.toml
api_key = None
try:
    api_key = st.secrets["OPENAI_API_KEY"]
except Exception:
    api_key = None

if not api_key:
    st.error("앱 설정에서 OpenAI API 키가 필요합니다. `.streamlit/secrets.toml`에 `OPENAI_API_KEY`를 설정하세요.")
    st.stop()

# Initialize OpenAI client
client = OpenAI(api_key=api_key)


def call_chat_api(system_prompt: str, user_prompt: str, model: str = "gpt-4o-mini") -> str:
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
        )
        # robust extraction of content
        content = ""
        try:
            content = resp.choices[0].message["content"]
        except Exception:
            try:
                content = resp.choices[0].message.content
            except Exception:
                content = str(resp)
        return content
    except Exception as e:
        return f"[Error calling OpenAI API] {e}"


def is_korean_word_only(s: str) -> bool:
    # If input contains only Korean characters and spaces and is short, treat as word lookup
    s_clean = s.strip()
    if not s_clean:
        return False
    # remove punctuation
    s_clean = re.sub(r'[\W_]+', '', s_clean)
    return bool(re.fullmatch(r'[\uac00-\ud7a3]+', s_clean)) and len(s_clean) <= 8


def is_english_sentence(s: str) -> bool:
    # Treat as English if it contains Latin letters and no Hangul characters
    if not s or not re.search(r'[A-Za-z]', s):
        return False
    if re.search(r'[\uac00-\ud7a3]', s):
        return False
    return True


def extract_corrected_sentence(response_text: str) -> str | None:
    """Parse '수정된 문장: <...>' from the assistant response. Return None if not found."""
    if not response_text:
        return None
    # Try to find a line starting with '수정된 문장:'
    m = re.search(r"수정된 문장:\s*(.+)", response_text)
    if m:
        return m.group(1).strip()
    # Fallback: try English label
    m = re.search(r"Corrected sentence:\s*(.+)", response_text)
    if m:
        return m.group(1).strip()
    return None


# Left column: input and upload (split into tabs for proofreading and word lookup)
col1, col2 = st.columns([2, 3])
with col1:
    st.header("입력 📝")
    tabs = st.tabs(["✍️ 첨삭", "🔎 단어 검색"])

    # 첨삭 탭: 텍스트 입력 또는 파일 업로드
    with tabs[0]:
        st.markdown("<div style='font-size:14px; font-weight:600;'>✍️ 첨삭 (문장 또는 파일)</div>", unsafe_allow_html=True)
        mode = st.radio("입력 방식", ["텍스트 입력", "파일 업로드"], index=0, key="proof_mode")
        user_text = ""
        uploaded_file = None
        if mode == "텍스트 입력":
            user_text = st.text_area("문장들을 입력하세요 (여러 문장 가능)")
            if st.button("첨삭 실행", key="proof_button"):
                if not user_text.strip():
                    st.warning("내용을 입력하세요.")
                else:
                    st.session_state.messages.append({"role": "user", "content": user_text})
                    sentences = split_into_sentences(user_text)
                    if not sentences:
                        sentences = [user_text]
                    changed_count = 0
                    for sent in sentences:
                        system = (
                            "당신은 한국어로 설명하는 문법 교정 도우미입니다. 사용자 문장을 문장 단위로 교정하되, '수정된 문장'과 '수정 이유(간단)'을 한국어로 제공합니다."
                        )
                        prompt = f"원문: {sent}\n요청: 문법 위주로 문장 단위 첨삭해 주세요. 출력 형식은:\n수정된 문장: <교정된 문장>\n수정 이유: <한글 설명>"
                        answer = call_chat_api(system, prompt)
                        corrected = extract_corrected_sentence(answer)
                        if corrected and corrected.strip() and corrected.strip() != sent.strip():
                            st.session_state.messages.append({"role": "assistant", "content": answer})
                            changed_count += 1

                    if changed_count == 0:
                        st.session_state.messages.append({"role": "assistant", "content": "변경된 문장이 없습니다."})
        else:
            uploaded_file = st.file_uploader("PDF 또는 이미지 업로드 (PDF, PNG, JPG, JPEG, TIFF)", type=["pdf", "png", "jpg", "jpeg", "tiff"], key="proof_upload")
            if uploaded_file is not None:
                st.session_state.messages.append({"role": "user", "content": f"파일 업로드: {uploaded_file.name}"})
                extracted = ""
                if uploaded_file.type == "application/pdf" or uploaded_file.name.lower().endswith('.pdf'):
                    extracted = extract_text_from_pdf(uploaded_file)
                    if not extracted:
                        st.warning("PDF에서 텍스트를 추출하지 못했습니다. 스캔된 PDF는 OCR이 필요합니다.")
                else:
                    extracted = ocr_image(uploaded_file)
                    if not extracted:
                        st.warning("이미지에서 텍스트를 추출하지 못했습니다. 서버에 tesseract가 설치되어 있는지 확인하세요.")

                if extracted:
                    st.info("추출된 텍스트에서 영어 문장만 골라 첨삭합니다. 잠시만 기다려주세요.")
                    sentences = split_into_sentences(extracted)
                    if not sentences:
                        sentences = [extracted]

                    english_sentences = [s for s in sentences if is_english_sentence(s)]
                    non_english_count = len(sentences) - len(english_sentences)

                    if not english_sentences:
                        st.warning("업로드된 파일에서 영어 문장을 찾지 못했습니다. 영어 문서인지 확인하세요.")
                    else:
                        # system prompt: correct English sentences, explanations in Korean
                        system = (
                            "You are an assistant that corrects English sentences. For each input sentence, return:\n"
                            "수정된 문장: <corrected English sentence>\n수정 이유: <한 Korean-line explanation about the correction>\n"
                            "Provide the explanation in Korean. Keep responses concise."
                        )
                        changed_count = 0
                        for sent in english_sentences:
                            prompt = f"원문: {sent}\n요청: 문법 위주로 문장 단위 첨삭해 주세요. 출력 형식은:\n수정된 문장: <교정된 문장>\n수정 이유: <한글 설명>"
                            answer = call_chat_api(system, prompt)
                            corrected = extract_corrected_sentence(answer)
                            if corrected and corrected.strip() and corrected.strip() != sent.strip():
                                st.session_state.messages.append({"role": "assistant", "content": answer})
                                changed_count += 1

                        if changed_count == 0:
                            st.session_state.messages.append({"role": "assistant", "content": "변경된 영어 문장이 없습니다."})

                        if non_english_count > 0:
                            st.info(f"{non_english_count}개의 비영어 문장은 첨삭 대상에서 제외되었습니다.")

    # 단어 검색 탭: 한글 단어를 입력해서 영어 번역/설명 받기
    with tabs[1]:
        st.subheader("🔎 모르는 단어 검색")
        lookup_word = st.text_input("한글 단어를 입력하세요", key="lookup_input")
        if st.button("검색", key="lookup_button"):
            if not lookup_word.strip():
                st.warning("검색할 단어를 입력하세요.")
            else:
                st.session_state.messages.append({"role": "user", "content": lookup_word})
                system = (
                    "You are a helpful assistant that translates a single Korean word into a concise English equivalent, and also provide 2-3 short English synonyms. Reply with:\n- English translation\n- Synonyms: (comma-separated, 2-3 items)\n- 한글 설명: (한 줄)\nKeep the response concise."
                )
                answer = call_chat_api(system, lookup_word)
                st.session_state.messages.append({"role": "assistant", "content": answer})

with col2:
    st.header("첨삭 내용 📋")
    # Display chat messages
    for message in st.session_state.messages:
        role = message.get("role", "assistant")
        with st.chat_message(role):
            st.markdown(message.get("content", ""))

    # Live chat input at the bottom for quick Q&A (also uses same backend)
    if prompt := st.chat_input("질문하거나 문장을 입력하세요..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        # detect Korean word lookup
        if is_korean_word_only(prompt):
            system = (
                "You are a helpful assistant that translates a single Korean word into a concise English equivalent, and also provide 2-3 short English synonyms. Reply with:\n- English translation\n- Synonyms: (comma-separated, 2-3 items)\n- 한글 설명: (한 줄)\nKeep the response concise."
            )
            answer = call_chat_api(system, prompt)
        else:
            # general assistant behavior: answer user questions or perform quick proofreading
            system = (
                "당신은 한국어로 대답하는 문장 첨삭 및 언어 도우미입니다. 요청이 문장 첨삭이라면 수정된 문장과 한글 설명을 제공하세요."
            )
            answer = call_chat_api(system, prompt)

        st.session_state.messages.append({"role": "assistant", "content": answer})
        with st.chat_message("assistant"):
            st.markdown(answer)
