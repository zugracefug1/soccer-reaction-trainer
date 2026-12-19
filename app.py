"""
축구 반응 훈련 (Soccer Reaction Trainer) - Streamlit 실행 파일
버전: 1.2.0

현재 기능
- 아이디·비밀번호 로그인 (계정은 Streamlit Cloud의 Secrets 에만 저장, 코드에는 없음)
- 로그인 실패 5번이면 30초 동안 막음, 로그아웃 버튼
- 로그인하면 app.html(휴대폰 훈련 화면, 훈련 19가지·성장 단계·월간 평가·레벨·미션·배지)을 띄우고, 기록은 아이디별로 브라우저에 저장
- 반응 시간 측정은 전부 브라우저 안에서 해서 서버 지연이 섞이지 않음

변경 이력
- 1.2.0 (2026-12-19) app.html v1.2.0 연결 (성장 단계·월간 평가·시즌·포지션별 판단·주간 리포트 추가)
- 1.1.0 (2026-12-19) app.html v1.1.0 연결 (실전 판단 훈련·레벨·미션·배지 추가)
- 1.0.0 (2026-12-19) 첫 버전: 로그인, 훈련 화면 연결
"""
import hmac
import json
import pathlib
import time

import streamlit as st

VER = "1.2.0"
HERE = pathlib.Path(__file__).parent

st.set_page_config(page_title="축구 반응 훈련", layout="centered", initial_sidebar_state="collapsed")
st.markdown(
    """<style>
    #MainMenu, header, footer {visibility: hidden;}
    .block-container {padding: 0.4rem 0.2rem 0 0.2rem; max-width: 560px;}
    </style>""",
    unsafe_allow_html=True,
)


def accounts() -> dict:
    """Secrets 의 [users] 표: 아이디 = "비밀번호"."""
    try:
        return {str(k): str(v) for k, v in st.secrets["users"].items()}
    except Exception:
        return {}


def login_screen(users: dict) -> None:
    st.markdown("### 축구 반응 훈련")
    if not users:
        st.warning("아직 계정이 없어요. Streamlit Cloud 앱의 Settings → Secrets 에 계정을 넣어 주세요.")
        st.code('[users]\nplayer1 = "비밀번호를-여기에"', language="toml")
        st.stop()
    ss = st.session_state
    wait = ss.get("lock_until", 0) - time.time()
    if wait > 0:
        st.error(f"로그인을 여러 번 틀렸어요. {int(wait) + 1}초 뒤에 다시 해 주세요.")
        st.stop()
    with st.form("login"):
        uid = st.text_input("아이디")
        pw = st.text_input("비밀번호", type="password")
        ok = st.form_submit_button("로그인", use_container_width=True)
    if ok:
        real = users.get(uid.strip())
        if real is not None and hmac.compare_digest(real.encode(), pw.encode()):
            ss.user = uid.strip()
            ss.fails = 0
            st.rerun()
        ss.fails = ss.get("fails", 0) + 1
        if ss.fails >= 5:
            ss.lock_until = time.time() + 30
            ss.fails = 0
        st.error("아이디나 비밀번호가 맞지 않아요.")
    st.stop()


users = accounts()
if "user" not in st.session_state or st.session_state.user not in users:
    login_screen(users)

user = st.session_state.user
html = (HERE / "app.html").read_text(encoding="utf-8")
html = html.replace("__USER__", json.dumps(user).replace("</", "<\\/"))
if hasattr(st, "iframe"):
    st.iframe(html, height=780)
else:  # 예전 Streamlit
    import streamlit.components.v1 as components

    components.html(html, height=780, scrolling=False)

col1, col2 = st.columns([3, 1])
col1.caption(f"{user} 로그인 · v{VER}")
if col2.button("로그아웃", use_container_width=True):
    del st.session_state["user"]
    st.rerun()
