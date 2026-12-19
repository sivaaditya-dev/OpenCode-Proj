"""ArikkAI - Doomsday-grade AI college notice intelligence dashboard."""

from __future__ import annotations

import streamlit as st

from src.config import GeminiConfigError, get_settings, validate_api_key
from src.database import DatabaseManager
from src.gemini_service import GeminiService
from src.ui.components import render_hero_header
from src.ui.pages import (
    render_chat,
    render_checklist,
    render_command_center,
    render_deadlines_conflicts,
    render_sidebar,
    _load_stats,
)
from src.ui.styles import inject_global_styles


st.set_page_config(
    page_title="ArikkAI | Notice Intelligence",
    page_icon="☢️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _init_session() -> None:
    """Initialize session state, DB, and Gemini service safely."""
    if "bootstrapped" in st.session_state:
        return

    # Load settings (do not require API key for boot)
    try:
        settings = get_settings(require_api_key=False)
    except Exception:
        # Last-resort fallback; should not happen
        settings = None

    st.session_state["settings"] = settings
    st.session_state.setdefault("selected_model", getattr(settings, "gemini_model", "gemini-helium") if settings else "gemini-helium")

    # Database init (graceful on stub)
    db = None
    db_error = None
    try:
        db_path = getattr(settings, "arikkai_db_path", "arikkai.db") if settings else "arikkai.db"
        db = DatabaseManager(db_path)
        db.init_db()
    except NotImplementedError:
        db_error = "Database backend is not wired yet (stub). The UI is ready; data features will activate once the DB module is implemented."
        # keep db object so method calls can be attempted and surfaced consistently
    except Exception as e:
        db_error = f"Database initialization error: {e}"
        db = db or None
    st.session_state["db"] = db
    st.session_state["db_error"] = db_error

    # Gemini service (no hard crash if key missing)
    api_ok = False
    api_msg = "GEMINI_API_KEY not configured."
    try:
        key = validate_api_key(getattr(settings, "gemini_api_key", None) if settings else None)
        api_ok = True
        api_msg = "API key detected. Ready for live Gemini extraction."
        _ = key
    except GeminiConfigError as e:
        api_ok = False
        api_msg = str(e)
    except Exception as e:
        api_ok = False
        api_msg = f"API key check failed: {e}"

    model = st.session_state.get("selected_model") or (getattr(settings, "gemini_model", "gemini-helium") if settings else "gemini-helium")
    fallback = getattr(settings, "gemini_fallback_model", "gemini-3.5-flash-lite") if settings else "gemini-3.5-flash-lite"
    api_key = getattr(settings, "gemini_api_key", None) if settings else None
    try:
        st.session_state["gemini"] = GeminiService(api_key=api_key or None, model=model, fallback_model=fallback)
    except Exception:
        # Service object construction should be cheap; keep None on unexpected failure
        st.session_state["gemini"] = None

    st.session_state["api_ok"] = api_ok
    st.session_state["api_msg"] = api_msg
    st.session_state.setdefault("api_health", {"ok": api_ok, "msg": api_msg, "model": model})
    st.session_state.setdefault("extractions_cache", {})
    st.session_state.setdefault("eligibility_cache", {})
    st.session_state.setdefault("last_answer_followups", [])

    # Load saved profile if possible
    if db is not None:
        try:
            profile = db.get_student_profile()
            st.session_state["student_profile"] = profile
        except Exception:
            st.session_state["student_profile"] = None
    else:
        st.session_state["student_profile"] = None

    st.session_state["bootstrapped"] = True


def main() -> None:
    inject_global_styles()
    _init_session()

    db_error = st.session_state.get("db_error")
    api_ok = bool(st.session_state.get("api_ok"))
    api_msg = str(st.session_state.get("api_msg", ""))
    active_model = str(st.session_state.get("selected_model", "gemini-helium"))

    # If we have a health check result, reflect it in header status
    health = st.session_state.get("api_health")
    if isinstance(health, dict) and health.get("msg"):
        header_ok = bool(health.get("ok")) if "ok" in health else api_ok
        header_msg = str(health.get("msg"))
        header_model = str(health.get("model") or active_model)
    else:
        header_ok = api_ok
        header_msg = api_msg
        header_model = active_model

    stats = {}
    try:
        stats = _load_stats()
    except Exception:
        stats = {}

    render_hero_header(stats, header_ok, header_msg, header_model)

    if db_error:
        st.info(db_error)

    # Sidebar
    try:
        render_sidebar()
    except NotImplementedError as e:
        st.sidebar.warning(f"Sidebar feature not wired yet: {e}")
    except Exception as e:
        st.sidebar.error(f"Sidebar error: {e}")

    # Main tabs
    tab1, tab2, tab3, tab4 = st.tabs([
        "☢ Command Center",
        "📡 Deadlines & Conflict Radar",
        "✅ Smart Checklist",
        "💬 Ask ArikkAI",
    ])

    with tab1:
        try:
            render_command_center()
        except NotImplementedError as e:
            st.info(f"Command Center backend not wired yet: {e}")
        except Exception as e:
            st.error(f"Command Center error: {e}")

    with tab2:
        try:
            render_deadlines_conflicts()
        except NotImplementedError as e:
            st.info(f"Deadlines/Conflicts backend not wired yet: {e}")
        except Exception as e:
            st.error(f"Deadlines/Conflicts error: {e}")

    with tab3:
        try:
            render_checklist()
        except NotImplementedError as e:
            st.info(f"Checklist backend not wired yet: {e}")
        except Exception as e:
            st.error(f"Checklist error: {e}")

    with tab4:
        try:
            render_chat()
        except NotImplementedError as e:
            st.info(f"Chat backend not wired yet: {e}")
        except Exception as e:
            st.error(f"Chat error: {e}")


main()
