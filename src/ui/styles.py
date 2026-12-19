"""Global styles and micro-interactions for the ArikkAI dashboard."""

from __future__ import annotations

import streamlit as st

DOOM_GREEN = "#39FF88"
DOOM_GREEN_DIM = "#1f7a4a"
BG = "#050A07"


def inject_global_styles() -> None:
    """Inject the ArikkAI 'Doomsday Obsidian' theme CSS/JS."""
    st.markdown(
        r"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@500;600;700;800&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap');

:root {
  --bg: #050A07;
  --bg-elev: rgba(10, 20, 15, 0.82);
  --bg-elev-solid: #0B1410;
  --panel: rgba(10, 22, 16, 0.78);
  --panel-2: rgba(14, 30, 22, 0.92);
  --line: rgba(57, 255, 136, 0.22);
  --line-strong: rgba(57, 255, 136, 0.55);
  --doom: #39FF88;
  --doom-soft: rgba(57, 255, 136, 0.12);
  --doom-glow: 0 0 0 1px rgba(57,255,136,0.25), 0 0 24px rgba(57,255,136,0.10), 0 10px 40px rgba(0,0,0,0.45);
  --text: #E7F7EE;
  --muted: #8BA39A;
  --muted-2: #A9C3B7;
  --crimson: #FF4D6D;
  --amber: #FFB454;
  --cyan: #39FF88;
  --emerald: #39FF88;
  --rose: #FF6B81;
  --indigo: #8BFFB0;
  --slate: #8BA39A;
  --radius: 16px;
  --radius-sm: 10px;
  --transition: 220ms cubic-bezier(0.2, 0.8, 0.2, 1);
  --mx: 50vw;
  --my: 20vh;
}

html, body, [class*="css"] {
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
  color: var(--text);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}

h1, h2, h3, h4, h5, h6,
.hero-wordmark, .kpi-value, .section-title, .card-title {
  font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
  letter-spacing: -0.02em;
}

code, pre, .mono, .citation-chip, .source-pill, .date-pill, .verbatim-quote {
  font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace !important;
}

/* ===== App canvas / doomsday atmosphere ===== */
.stApp {
  background:
    radial-gradient(900px 500px at 15% -10%, rgba(57, 255, 136, 0.16), transparent 60%),
    radial-gradient(700px 420px at 85% -5%, rgba(57, 255, 136, 0.08), transparent 60%),
    radial-gradient(600px 300px at 50% 120%, rgba(57, 255, 136, 0.06), transparent 60%),
    linear-gradient(180deg, #050A07 0%, #040806 100%) !important;
  color: var(--text);
}

/* Cursor-reactive toxic spotlight */
.stApp::before {
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(600px 360px at var(--mx) var(--my), rgba(57, 255, 136, 0.10), transparent 55%);
  z-index: 0;
  transition: background 80ms linear;
}

/* subtle scanline texture */
.stApp::after {
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background: repeating-linear-gradient(
    to bottom,
    rgba(255,255,255,0.00) 0px,
    rgba(255,255,255,0.00) 2px,
    rgba(0,0,0,0.07) 3px,
    rgba(0,0,0,0.07) 4px
  );
  mix-blend-mode: soft-light;
  opacity: 0.22;
  z-index: 0;
}

[data-testid="stAppViewContainer"] {
  background: transparent !important;
  transform-origin: center center;
  transition: transform 180ms ease-out;
  will-change: transform;
}
[data-testid="stHeader"] {
  background: rgba(5,10,7,0.35) !important;
  backdrop-filter: blur(8px);
  border-bottom: 1px solid rgba(57,255,136,0.08);
}
[data-testid="stDecoration"] { display: none !important; }
footer { visibility: hidden !important; height: 0 !important; }
#MainMenu { visibility: hidden !important; }
[data-testid="stToolbar"] { right: 0.75rem; }

.block-container {
  padding-top: 1.2rem !important;
  padding-bottom: 2.5rem !important;
  max-width: 1460px !important;
  position: relative;
  z-index: 1;
}

/* ===== Sidebar (Control Dock) ===== */
section[data-testid="stSidebar"] {
  background: linear-gradient(180deg, rgba(7,16,12,0.98) 0%, rgba(5,10,7,0.98) 100%) !important;
  border-right: 1px solid rgba(57,255,136,0.22) !important;
  box-shadow: 8px 0 40px rgba(0,0,0,0.35), inset -1px 0 0 rgba(57,255,136,0.08);
}
section[data-testid="stSidebar"] > div { padding-top: 1rem !important; }
section[data-testid="stSidebar"] .block-container { padding-top: 0.5rem !important; }

/* ===== Typography / labels ===== */
p, li, label, span, div { color: var(--text); }
.small-muted, .muted { color: var(--muted) !important; }
.section-kicker {
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: #7DFFB0;
  margin-bottom: 0.25rem;
}
.section-title {
  font-size: 1.35rem;
  font-weight: 800;
  color: #F1FFF7;
  margin: 0 0 0.2rem 0;
}
.section-subtitle {
  color: var(--muted);
  font-size: 0.92rem;
  margin-bottom: 0.9rem;
}

/* ===== Bento cards ===== */
.bento-card, .glass-card {
  background: linear-gradient(180deg, rgba(14, 28, 21, 0.86) 0%, rgba(8, 18, 13, 0.86) 100%);
  border: 1px solid rgba(57, 255, 136, 0.20);
  border-radius: var(--radius);
  padding: 1.1rem 1.15rem;
  box-shadow: 0 0 0 1px rgba(57,255,136,0.06), 0 12px 40px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.03);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  transition: transform var(--transition), box-shadow var(--transition), border-color var(--transition);
  position: relative;
  overflow: hidden;
  margin-bottom: 0.9rem;
}
.bento-card:hover, .glass-card:hover {
  transform: translateY(-3px) scale(1.012);
  border-color: rgba(57, 255, 136, 0.55);
  box-shadow: 0 0 0 1px rgba(57,255,136,0.28), 0 0 28px rgba(57,255,136,0.10), 0 18px 50px rgba(0,0,0,0.45);
}
.bento-card::before {
  content: "";
  position: absolute;
  top: 0; left: 0; right: 0; height: 1px;
  background: linear-gradient(90deg, transparent, rgba(57,255,136,0.65), transparent);
  opacity: 0.7;
}

/* ===== Hero header ===== */
.hero-shell {
  background: linear-gradient(135deg, rgba(10,24,17,0.92) 0%, rgba(8,16,13,0.88) 45%, rgba(12,28,19,0.92) 100%);
  border: 1px solid rgba(57, 255, 136, 0.28);
  border-radius: 20px;
  padding: 1.3rem 1.4rem;
  margin-bottom: 1rem;
  box-shadow: 0 0 0 1px rgba(57,255,136,0.10), 0 0 40px rgba(57,255,136,0.06), 0 18px 60px rgba(0,0,0,0.45);
  position: relative;
  overflow: hidden;
}
.hero-shell::after {
  content: "";
  position: absolute;
  top: -120px; right: -80px;
  width: 320px; height: 320px;
  background: radial-gradient(circle, rgba(57,255,136,0.18) 0%, transparent 68%);
  pointer-events: none;
}
.hero-topline {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}
.hero-wordmark {
  font-size: 2rem;
  font-weight: 800;
  line-height: 1;
  margin: 0;
  background: linear-gradient(135deg, #DFFFF0 0%, #39FF88 45%, #8BFFBF 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  filter: drop-shadow(0 0 18px rgba(57,255,136,0.12));
}
.hero-subtitle {
  margin-top: 0.45rem;
  color: #9FC7B3;
  font-size: 0.96rem;
  font-weight: 500;
}
.hero-meta {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.status-pill, .model-chip, .stress-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  padding: 0.42rem 0.8rem;
  border-radius: 999px;
  font-size: 0.76rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  border: 1px solid rgba(57,255,136,0.22);
  background: rgba(10, 22, 16, 0.75);
  color: #DDF9EA;
  white-space: nowrap;
}
.status-dot {
  width: 8px; height: 8px;
  border-radius: 50%;
  display: inline-block;
  background: #39FF88;
  box-shadow: 0 0 0 4px rgba(57,255,136,0.10), 0 0 14px rgba(57,255,136,0.95);
  animation: pulseDot 1.8s ease-in-out infinite;
}
.status-dot.amber {
  background: #FFB454;
  box-shadow: 0 0 0 4px rgba(255,180,84,0.10), 0 0 14px rgba(255,180,84,0.85);
}
.status-dot.red {
  background: #FF4D6D;
  box-shadow: 0 0 0 4px rgba(255,77,109,0.10), 0 0 14px rgba(255,77,109,0.85);
}
@keyframes pulseDot {
  0%, 100% { transform: scale(1); opacity: 1; }
  50% { transform: scale(1.35); opacity: 0.55; }
}
.model-chip {
  color: #BFFFD9;
  border-color: rgba(57,255,136,0.28);
  background: rgba(57,255,136,0.06);
}
.stress-pill.calm { color: #7DFFB0; border-color: rgba(57,255,136,0.35); background: rgba(57,255,136,0.08); }
.stress-pill.moderate { color: #7DD3FC; border-color: rgba(125,211,252,0.35); background: rgba(125,211,252,0.08); }
.stress-pill.high { color: #FFCC7A; border-color: rgba(255,180,84,0.40); background: rgba(255,180,84,0.10); }
.stress-pill.critical { color: #FF8FA0; border-color: rgba(255,77,109,0.45); background: rgba(255,77,109,0.10); box-shadow: 0 0 18px rgba(255,77,109,0.12); }

/* ===== KPI cards ===== */
.kpi-card {
  background: linear-gradient(180deg, rgba(13,28,20,0.88) 0%, rgba(8,18,13,0.90) 100%);
  border: 1px solid rgba(57,255,136,0.20);
  border-radius: 16px;
  padding: 1rem 1rem 0.95rem 1rem;
  min-height: 132px;
  position: relative;
  overflow: hidden;
  box-shadow: 0 10px 28px rgba(0,0,0,0.28);
  transition: transform var(--transition), border-color var(--transition), box-shadow var(--transition);
}
.kpi-card:hover {
  transform: translateY(-3px) scale(1.01);
  border-color: rgba(57,255,136,0.48);
  box-shadow: 0 0 0 1px rgba(57,255,136,0.18), 0 0 24px rgba(57,255,136,0.08), 0 16px 36px rgba(0,0,0,0.35);
}
.kpi-accent {
  position: absolute;
  top: 0; left: 14px; right: 14px;
  height: 3px;
  border-radius: 0 0 4px 4px;
  background: linear-gradient(90deg, rgba(57,255,136,0.95), rgba(57,255,136,0.15));
  box-shadow: 0 0 16px rgba(57,255,136,0.35);
}
.kpi-accent.amber { background: linear-gradient(90deg, #FFB454, rgba(255,180,84,0.15)); box-shadow: 0 0 16px rgba(255,180,84,0.28); }
.kpi-accent.crimson { background: linear-gradient(90deg, #FF4D6D, rgba(255,77,109,0.15)); box-shadow: 0 0 16px rgba(255,77,109,0.28); }
.kpi-accent.cyan { background: linear-gradient(90deg, #7DFFB0, rgba(57,255,136,0.15)); }
.kpi-label {
  font-size: 0.74rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #8FB7A4;
  margin-top: 0.35rem;
  margin-bottom: 0.45rem;
}
.kpi-value {
  font-size: 2rem;
  font-weight: 800;
  line-height: 1;
  color: #F2FFF8;
  margin-bottom: 0.45rem;
  font-variant-numeric: tabular-nums;
}
.kpi-sub {
  font-size: 0.78rem;
  color: #93AF9F;
  line-height: 1.35;
}
.kpi-card.danger {
  border-color: rgba(255,77,109,0.35);
  box-shadow: 0 0 0 1px rgba(255,77,109,0.10), 0 0 26px rgba(255,77,109,0.08), 0 10px 28px rgba(0,0,0,0.28);
}

/* ===== Pills / badges ===== */
.badge-row { display: flex; flex-wrap: wrap; gap: 0.45rem; margin: 0.35rem 0 0.55rem 0; }
.pill {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.28rem 0.62rem;
  border-radius: 999px;
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  border: 1px solid rgba(148,163,184,0.20);
  background: rgba(148,163,184,0.08);
  color: #D7E7DF;
  white-space: nowrap;
}
.pill-green, .pill-eligible { color: #86FFBA; background: rgba(57,255,136,0.10); border-color: rgba(57,255,136,0.32); }
.pill-amber, .pill-medium, .pill-partial { color: #FFD08A; background: rgba(255,180,84,0.10); border-color: rgba(255,180,84,0.32); }
.pill-red, .pill-critical, .pill-not-eligible { color: #FF9AAC; background: rgba(255,77,109,0.10); border-color: rgba(255,77,109,0.34); }
.pill-slate, .pill-low { color: #C6D6CF; background: rgba(139,163,154,0.10); border-color: rgba(139,163,154,0.28); }
.pill-cyan, .pill-high { color: #9DFFC8; background: rgba(57,255,136,0.10); border-color: rgba(57,255,136,0.30); }
.pill-indigo, .pill-unknown { color: #C2FFD8; background: rgba(139,255,176,0.08); border-color: rgba(139,255,176,0.26); }
.pill-rose { color: #FF9FB0; background: rgba(255,107,129,0.10); border-color: rgba(255,107,129,0.30); }

/* category tints */
.pill-cat-exam { color: #FFB3C0; background: rgba(255,77,109,0.10); border-color: rgba(255,77,109,0.28); }
.pill-cat-scholarship { color: #A7FFCA; background: rgba(57,255,136,0.10); border-color: rgba(57,255,136,0.28); }
.pill-cat-fee { color: #FFD28F; background: rgba(255,180,84,0.10); border-color: rgba(255,180,84,0.28); }
.pill-cat-event { color: #BFE7FF; background: rgba(125,211,252,0.10); border-color: rgba(125,211,252,0.28); }
.pill-cat-academic { color: #CFFFE2; background: rgba(57,255,136,0.08); border-color: rgba(57,255,136,0.24); }
.pill-cat-hostel { color: #E4C8FF; background: rgba(196,149,255,0.10); border-color: rgba(196,149,255,0.26); }
.pill-cat-placement { color: #B8FFD7; background: rgba(100,255,170,0.10); border-color: rgba(100,255,170,0.26); }
.pill-cat-general { color: #D0DDD7; background: rgba(148,163,184,0.10); border-color: rgba(148,163,184,0.24); }

/* ===== Notice / content elements ===== */
.card-title {
  font-size: 1.08rem;
  font-weight: 800;
  color: #F2FFF8;
  margin-bottom: 0.15rem;
  line-height: 1.25;
}
.card-meta {
  color: #8EA79C;
  font-size: 0.76rem;
  margin-bottom: 0.55rem;
}
.card-summary {
  color: #D5E8DE;
  font-size: 0.9rem;
  line-height: 1.65;
  margin: 0.5rem 0 0.7rem 0;
}
.warn-strip {
  margin: 0.7rem 0;
  padding: 0.75rem 0.85rem;
  border-radius: 10px;
  border: 1px solid rgba(255,180,84,0.28);
  background: linear-gradient(90deg, rgba(255,180,84,0.12), rgba(255,180,84,0.04));
  color: #FFE0A8;
  font-size: 0.8rem;
  line-height: 1.55;
}
.warn-strip strong { color: #FFD58F; }
.warn-strip.danger {
  border-color: rgba(255,77,109,0.30);
  background: linear-gradient(90deg, rgba(255,77,109,0.13), rgba(255,77,109,0.04));
  color: #FFC4CE;
}
.doc-chip {
  display: inline-flex;
  align-items: center;
  padding: 0.32rem 0.62rem;
  margin: 0.18rem 0.28rem 0.18rem 0;
  border-radius: 8px;
  font-size: 0.72rem;
  font-weight: 600;
  color: #D8F7E8;
  background: rgba(57,255,136,0.06);
  border: 1px solid rgba(57,255,136,0.18);
}
.kv-label {
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #89A99A;
  margin-bottom: 0.35rem;
}
.divider {
  height: 1px;
  background: linear-gradient(90deg, rgba(57,255,136,0.28), rgba(57,255,136,0.04));
  margin: 0.85rem 0;
}
.empty-state {
  padding: 1.6rem 1.2rem;
  text-align: center;
  border: 1px dashed rgba(57,255,136,0.28);
  border-radius: 16px;
  background: rgba(10,20,15,0.45);
  color: #9AB8AA;
}
.empty-state .empty-icon { font-size: 1.8rem; margin-bottom: 0.4rem; }
.empty-state .empty-title { font-weight: 800; color: #E9FBF2; margin-bottom: 0.25rem; font-family: 'Plus Jakarta Sans', sans-serif; }
.empty-state .empty-copy { font-size: 0.86rem; color: #93AE9F; }

/* ===== Conflict radar ===== */
.conflict-card {
  background: linear-gradient(180deg, rgba(24, 12, 16, 0.82) 0%, rgba(14, 16, 14, 0.88) 100%);
  border: 1px solid rgba(255,77,109,0.28);
  border-left: 5px solid #FF4D6D;
  border-radius: 16px;
  padding: 1rem 1.1rem;
  margin-bottom: 0.9rem;
  box-shadow: 0 0 0 1px rgba(255,77,109,0.08), 0 0 28px rgba(255,77,109,0.07), 0 14px 34px rgba(0,0,0,0.34);
  position: relative;
  overflow: hidden;
}
.conflict-card.severity-high { border-left-color: #FF6A3D; border-color: rgba(255,106,61,0.28); }
.conflict-card.severity-medium { border-left-color: #FFB454; border-color: rgba(255,180,84,0.28); box-shadow: 0 0 0 1px rgba(255,180,84,0.06), 0 0 24px rgba(255,180,84,0.06), 0 14px 34px rgba(0,0,0,0.34); }
.conflict-card.severity-low { border-left-color: #8FB7A4; border-color: rgba(143,183,164,0.22); box-shadow: 0 10px 28px rgba(0,0,0,0.28); }
.conflict-title {
  font-size: 1rem;
  font-weight: 800;
  color: #FFF1F3;
  margin: 0.2rem 0 0.55rem 0;
}
.conflict-compare {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin: 0.55rem 0 0.7rem 0;
}
.source-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.34rem 0.7rem;
  border-radius: 8px;
  font-size: 0.72rem;
  font-weight: 600;
  color: #EAFBF2;
  background: rgba(57,255,136,0.06);
  border: 1px solid rgba(57,255,136,0.20);
}
.source-pill.vs {
  color: #FFB0BC;
  background: rgba(255,77,109,0.10);
  border-color: rgba(255,77,109,0.28);
  font-weight: 800;
}
.date-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.3rem 0.65rem;
  border-radius: 8px;
  font-size: 0.72rem;
  font-weight: 700;
  color: #FFE1A6;
  background: rgba(255,180,84,0.10);
  border: 1px solid rgba(255,180,84,0.28);
}
.resolution-box {
  margin-top: 0.75rem;
  padding: 0.75rem 0.85rem;
  border-radius: 10px;
  background: rgba(57,255,136,0.07);
  border: 1px solid rgba(57,255,136,0.22);
  color: #CFFFE4;
  font-size: 0.8rem;
  line-height: 1.55;
}
.resolution-box strong { color: #7DFFB0; }

/* ===== Timeline / crunch ===== */
.timeline-wrap { display: flex; flex-direction: column; gap: 0.75rem; margin: 0.5rem 0 1rem 0; }
.timeline-group {
  display: grid;
  grid-template-columns: 150px 1fr;
  gap: 0.9rem;
  align-items: stretch;
}
.timeline-date {
  padding: 0.9rem 0.8rem;
  border-radius: 14px;
  background: rgba(10,22,16,0.78);
  border: 1px solid rgba(57,255,136,0.20);
  box-shadow: 0 8px 24px rgba(0,0,0,0.22);
}
.timeline-date .tday {
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #8FB7A4;
}
.timeline-date .tdate {
  font-size: 1rem;
  font-weight: 800;
  color: #F0FFF7;
  margin-top: 0.25rem;
  font-family: 'JetBrains Mono', monospace;
}
.timeline-date .tcount {
  margin-top: 0.45rem;
  font-size: 0.72rem;
  color: #98B2A5;
}
.timeline-date.crunch {
  border-color: rgba(255,180,84,0.42);
  background: linear-gradient(180deg, rgba(40,24,10,0.72), rgba(18,18,12,0.84));
  box-shadow: 0 0 0 1px rgba(255,180,84,0.10), 0 0 24px rgba(255,180,84,0.08);
}
.timeline-items {
  padding: 0.85rem 0.9rem;
  border-radius: 14px;
  background: rgba(10,20,15,0.62);
  border: 1px solid rgba(57,255,136,0.14);
}
.timeline-item {
  padding: 0.55rem 0;
  border-bottom: 1px dashed rgba(57,255,136,0.12);
}
.timeline-item:last-child { border-bottom: none; padding-bottom: 0; }
.timeline-item:first-child { padding-top: 0; }
.timeline-item-title { font-weight: 700; color: #ECFAF2; font-size: 0.88rem; }
.timeline-item-meta { color: #95AEA1; font-size: 0.75rem; margin-top: 0.2rem; }
.crunch-badge {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  margin-top: 0.55rem;
  padding: 0.28rem 0.6rem;
  border-radius: 999px;
  font-size: 0.66rem;
  font-weight: 800;
  letter-spacing: 0.05em;
  color: #FFD79A;
  background: rgba(255,180,84,0.12);
  border: 1px solid rgba(255,180,84,0.34);
  box-shadow: 0 0 16px rgba(255,180,84,0.10);
}
.crunch-badge.critical {
  color: #FFB0BE;
  background: rgba(255,77,109,0.12);
  border-color: rgba(255,77,109,0.34);
  box-shadow: 0 0 16px rgba(255,77,109,0.10);
}
@media (max-width: 900px) {
  .timeline-group { grid-template-columns: 1fr; gap: 0.55rem; }
}

/* ===== Chat ===== */
.chat-bubble {
  padding: 0.95rem 1rem;
  border-radius: 14px;
  margin: 0.35rem 0 0.8rem 0;
  border: 1px solid rgba(57,255,136,0.16);
  background: rgba(10,20,15,0.72);
  box-shadow: 0 8px 24px rgba(0,0,0,0.20);
}
.chat-bubble.user {
  background: linear-gradient(180deg, rgba(20, 44, 32, 0.78), rgba(12, 28, 20, 0.78));
  border-color: rgba(57,255,136,0.28);
  margin-left: 2rem;
}
.chat-bubble.assistant {
  background: linear-gradient(180deg, rgba(11, 22, 17, 0.88), rgba(8, 16, 12, 0.88));
  border-color: rgba(57,255,136,0.16);
  margin-right: 2rem;
}
.chat-role {
  font-size: 0.68rem;
  font-weight: 800;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: #8FB7A4;
  margin-bottom: 0.4rem;
}
.chat-content { font-size: 0.9rem; line-height: 1.7; color: #E6F6EE; white-space: pre-wrap; }
.citation-chip {
  display: inline-flex;
  align-items: center;
  padding: 0.1rem 0.45rem;
  margin: 0 0.15rem;
  border-radius: 6px;
  font-size: 0.74rem;
  font-weight: 600;
  color: #A8FFD0;
  background: rgba(57,255,136,0.10);
  border: 1px solid rgba(57,255,136,0.26);
}
.confidence-row { margin-top: 0.65rem; display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
.verbatim-quote {
  padding: 0.7rem 0.8rem;
  margin: 0.45rem 0;
  border-radius: 10px;
  background: rgba(57,255,136,0.04);
  border: 1px solid rgba(57,255,136,0.12);
  color: #CFE6DA;
  font-size: 0.76rem;
  line-height: 1.6;
  white-space: pre-wrap;
}
.verbatim-src {
  font-size: 0.68rem;
  color: #8BFFBF;
  margin-bottom: 0.3rem;
  font-weight: 700;
}

/* ===== Buttons / inputs / tabs ===== */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {
  border-radius: 10px !important;
  border: 1px solid rgba(57,255,136,0.35) !important;
  background: linear-gradient(180deg, rgba(27, 72, 48, 0.95) 0%, rgba(16, 46, 31, 0.95) 100%) !important;
  color: #ECFFF5 !important;
  font-weight: 700 !important;
  font-family: 'Inter', sans-serif !important;
  padding: 0.55rem 1rem !important;
  box-shadow: 0 0 0 1px rgba(57,255,136,0.10), 0 8px 20px rgba(0,0,0,0.25) !important;
  transition: all 180ms ease !important;
}
.stButton > button:hover, .stDownloadButton > button:hover, .stFormSubmitButton > button:hover {
  transform: translateY(-1px) scale(1.01);
  border-color: rgba(57,255,136,0.72) !important;
  box-shadow: 0 0 0 1px rgba(57,255,136,0.24), 0 0 22px rgba(57,255,136,0.12), 0 10px 24px rgba(0,0,0,0.30) !important;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
  background: linear-gradient(180deg, rgba(57, 255, 136, 0.95) 0%, rgba(28, 180, 95, 0.95) 100%) !important;
  color: #05210F !important;
  border-color: rgba(140,255,190,0.75) !important;
  text-shadow: none !important;
}
.stButton > button:active, .stDownloadButton > button:active, .stFormSubmitButton > button:active {
  transform: translateY(0px) scale(0.995);
}

/* Inputs */
[data-baseweb="input"] > div, [data-baseweb="select"] > div,
[data-baseweb="base-input"] > div, [data-baseweb="textarea"] > div {
  background-color: rgba(8, 18, 13, 0.88) !important;
  border-color: rgba(57,255,136,0.20) !important;
  border-radius: 10px !important;
}
[data-baseweb="input"] > div:focus-within, [data-baseweb="select"] > div:focus-within,
[data-baseweb="textarea"] > div:focus-within {
  border-color: rgba(57,255,136,0.62) !important;
  box-shadow: 0 0 0 2px rgba(57,255,136,0.10) !important;
}
input, textarea { color: #ECFAF3 !important; }

/* Tabs -> segmented pill feel */
.stTabs [data-baseweb="tab-list"] {
  gap: 0.45rem;
  background: rgba(8, 18, 13, 0.72);
  padding: 0.4rem;
  border-radius: 14px;
  border: 1px solid rgba(57,255,136,0.18);
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.02);
}
.stTabs [data-baseweb="tab"] {
  height: auto;
  padding: 0.65rem 1rem;
  border-radius: 10px;
  color: #9AB8A9;
  font-weight: 700;
  background: transparent;
  border: 1px solid transparent;
}
.stTabs [data-baseweb="tab"]:hover {
  color: #DFFFEF;
  background: rgba(57,255,136,0.06);
}
.stTabs [aria-selected="true"] {
  background: rgba(57,255,136,0.12) !important;
  color: #A9FFD0 !important;
  border: 1px solid rgba(57,255,136,0.35) !important;
  box-shadow: 0 0 18px rgba(57,255,136,0.06);
}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {
  display: none !important;
}

/* Expander */
details {
  background: rgba(9, 20, 15, 0.55) !important;
  border: 1px solid rgba(57,255,136,0.16) !important;
  border-radius: 12px !important;
}
details summary { color: #DDF7EA !important; font-weight: 600 !important; }

/* Metrics fallback */
[data-testid="stMetric"] {
  background: rgba(10,22,16,0.72);
  border: 1px solid rgba(57,255,136,0.18);
  border-radius: 14px;
  padding: 0.8rem 1rem;
}
[data-testid="stMetricLabel"] { color: #93AE9F !important; }
[data-testid="stMetricValue"] { color: #F1FFF7 !important; font-family: 'Plus Jakarta Sans', sans-serif !important; }

/* Progress */
.stProgress > div > div > div > div {
  background: linear-gradient(90deg, #1FA85D, #39FF88) !important;
  box-shadow: 0 0 14px rgba(57,255,136,0.35);
}

/* Scrollbars */
::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-track { background: #07110D; }
::-webkit-scrollbar-thumb {
  background: linear-gradient(180deg, #1D6A45, #2A8E5D);
  border-radius: 10px;
  border: 2px solid #07110D;
}
::-webkit-scrollbar-thumb:hover { background: linear-gradient(180deg, #2A8E5D, #39FF88); }

/* Alerts */
[data-testid="stAlert"] {
  border-radius: 12px !important;
  border: 1px solid rgba(57,255,136,0.18) !important;
}

/* Sidebar mini header */
.sidebar-brand {
  padding: 0.2rem 0 0.8rem 0;
  margin-bottom: 0.2rem;
  border-bottom: 1px solid rgba(57,255,136,0.14);
}
.sidebar-brand .sb-title {
  font-family: 'Plus Jakarta Sans', sans-serif;
  font-size: 1.35rem;
  font-weight: 800;
  color: #EFFFF7;
  letter-spacing: -0.02em;
}
.sidebar-brand .sb-title span { color: #39FF88; }
.sidebar-brand .sb-sub {
  font-size: 0.74rem;
  color: #8FAEA1;
  margin-top: 0.2rem;
}
.sidebar-section-label {
  font-size: 0.67rem;
  font-weight: 800;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: #7DFFB0;
  margin: 0.2rem 0 0.35rem 0;
}

/* Compact list items */
.mini-note {
  padding: 0.55rem 0.65rem;
  border-radius: 10px;
  background: rgba(57,255,136,0.04);
  border: 1px solid rgba(57,255,136,0.12);
  margin-bottom: 0.45rem;
  font-size: 0.78rem;
}
.mini-note .mn-title { color: #EAFBF2; font-weight: 700; }
.mini-note .mn-meta { color: #8EA79C; font-size: 0.7rem; margin-top: 0.15rem; }

/* Make radio/checkbox accent feel on-brand */
input[type="checkbox"] { accent-color: #39FF88; }
</style>

<script>
(function() {
  const doc = window.parent && window.parent.document ? window.parent.document : document;
  if (doc.__arikkaiDoomInit) return;
  doc.__arikkaiDoomInit = true;

  // --- Cursor spotlight + subtle screen zoom/tilt ---
  const app = doc.querySelector('[data-testid="stAppViewContainer"]');
  const root = doc.documentElement;
  function onMove(e) {
    const x = e.clientX || (e.touches && e.touches[0] && e.touches[0].clientX) || window.innerWidth/2;
    const y = e.clientY || (e.touches && e.touches[0] && e.touches[0].clientY) || window.innerHeight/2;
    root.style.setProperty('--mx', x + 'px');
    root.style.setProperty('--my', y + 'px');
    if (app) {
      const nx = (x / window.innerWidth - 0.5);
      const ny = (y / window.innerHeight - 0.5);
      const tx = nx * 6;
      const ty = ny * 6;
      const rx = (-ny) * 1.1;
      const ry = nx * 1.1;
      app.style.transform = `perspective(1600px) translate3d(${tx}px, ${ty}px, 0) rotateX(${rx}deg) rotateY(${ry}deg) scale(1.008)`;
    }
  }
  function onLeave() {
    if (app) app.style.transform = 'perspective(1600px) translate3d(0,0,0) rotateX(0deg) rotateY(0deg) scale(1)';
  }
  window.addEventListener('mousemove', onMove, {passive: true});
  window.addEventListener('mouseleave', onLeave, {passive: true});

  // --- Rugged / industrial click sound (Web Audio, no external asset) ---
  let audioCtx = null;
  function ensureAudio() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) audioCtx = new AC();
    }
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function ruggedClick(intensity) {
    const ctx = ensureAudio();
    if (!ctx) return;
    const t = ctx.currentTime;
    const dur = 0.16;
    const bufferSize = Math.floor(ctx.sampleRate * dur);
    const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < bufferSize; i++) {
      // crunchy noise + decaying thump
      const decay = Math.exp(-i / (bufferSize * 0.12));
      const grit = (Math.random() * 2 - 1) * decay;
      const thump = Math.sin(2 * Math.PI * 58 * (i / ctx.sampleRate)) * Math.exp(-i / (bufferSize * 0.10));
      data[i] = (grit * 0.55 + thump * 0.65) * (intensity || 1);
    }
    const src = ctx.createBufferSource();
    src.buffer = buffer;

    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.setValueAtTime(1800, t);
    filter.frequency.exponentialRampToValueAtTime(220, t + dur);

    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.22 * (intensity || 1), t);
    gain.gain.exponentialRampToValueAtTime(0.001, t + dur);

    // metallic ping layer
    const osc = ctx.createOscillator();
    osc.type = 'square';
    osc.frequency.setValueAtTime(140, t);
    osc.frequency.exponentialRampToValueAtTime(52, t + 0.06);
    const og = ctx.createGain();
    og.gain.setValueAtTime(0.06 * (intensity || 1), t);
    og.gain.exponentialRampToValueAtTime(0.001, t + 0.07);

    src.connect(filter); filter.connect(gain); gain.connect(ctx.destination);
    osc.connect(og); og.connect(ctx.destination);
    src.start(t); osc.start(t);
    osc.stop(t + 0.08);
  }

  function shouldSound(el) {
    if (!el || !el.closest) return false;
    return !!el.closest('button, [role="tab"], [data-baseweb="tab"], summary, [data-testid="stExpander"], input[type="checkbox"], [role="button"], a');
  }

  doc.addEventListener('click', function(e) {
    try {
      if (shouldSound(e.target)) ruggedClick(1.0);
    } catch (err) {}
  }, true);

  doc.addEventListener('keydown', function(e) {
    if (e.key === 'Enter' || e.key === ' ') {
      try { if (shouldSound(e.target)) ruggedClick(0.7); } catch (err) {}
    }
  }, true);
})();
</script>
        """,
        unsafe_allow_html=True,
    )
